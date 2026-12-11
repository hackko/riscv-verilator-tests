# Experimentos

Todo se reproduce con:

```bash
make experiments          # = python3 scripts/experiments.py ; reporte en build/experiments.md
```

Tarda ~20 s (compila 4 configuraciones del core). Los números de abajo son los que da
exactamente esta versión del repo.

La idea de cada experimento es la misma que en un equipo de verificación: **cambiar una
cosa, medir, y explicar el resultado**.

---

## E1. Barrel shifter: área vs ciclos

PicoRV32 puede hacer los desplazamientos (`sll`, `srl`, `sra` y sus versiones con
inmediato) de dos formas:

- `BARREL_SHIFTER=1`: un desplazador combinacional, cualquier distancia en 1 ciclo (más
  área: un multiplexor de 5 niveles × 32 bits).
- `BARREL_SHIFTER=0`: desplaza 1 bit (o 4) por ciclo; menos área, más ciclos.

| prueba | ciclos BARREL=1 | ciclos BARREL=0 | más lento |
| --- | --- | --- | --- |
| sll | 2011 | 2289 | x1.14 |
| slli | 976 | 1131 | x1.16 |
| srl | 2063 | 2352 | x1.14 |
| srli | 1012 | 1157 | x1.14 |
| sra | 2087 | 2376 | x1.14 |
| srai | 1036 | 1181 | x1.14 |

**Qué aprender:**

- La funcionalidad no cambia: con `python3 scripts/run_suite.py --barrel 0` siguen siendo
  48/51 y las trazas son idénticas a Spike. Solo cambia el tiempo.
- Solo ~14% más lento en la prueba completa porque la mayoría de sus instrucciones son
  `li` y `bne` que preparan y revisan cada caso; los desplazamientos son una minoría. En un programa lleno de
  desplazamientos (criptografía, compresión) la diferencia sería mucho mayor.
- Así se elige una configuración de IP: se mide con la carga real, no con una instrucción
  aislada.

## E2. Multiplicador iterativo vs rápido

- `ENABLE_FAST_MUL=0` (por defecto): multiplica en ~32 ciclos, sumando y desplazando.
- `ENABLE_FAST_MUL=1`: un multiplicador de un solo ciclo (usa bloques DSP en un FPGA).

| prueba | ciclos iterativo | ciclos FAST_MUL | más rápido |
| --- | --- | --- | --- |
| mul | 3711 | 1977 | x1.88 |
| mulh | 5207 | 1973 | x2.64 |
| mulhsu | 5207 | 1973 | x2.64 |
| mulhu | 5207 | 1973 | x2.64 |

**Qué aprender:**

- `mulh*` (parte alta del producto de 64 bits) cuesta más que `mul` en el iterativo porque
  necesita los 64 bits; con el rápido, todas cuestan lo mismo.
- Con `FAST_MUL` el CPI de estas pruebas baja de 8–11.5 a ~4.4, igual que una suma.
- Para una NPU o un core que corre IA, la unidad de multiplicar-acumular es lo primero que
  se acelera (ver el proyecto [mini-npu](https://github.com/hackko/mini-npu)).

## E3. Un bug inyectado: ¿cuántas pruebas lo detectan?

Con `INJECT_BUG=1`, `test_soc.sv` tiene un error a propósito en el **sistema de memoria**
(no en el core): un store de un byte (`mem_wstrb` con un solo bit) escribe la palabra
completa.

```systemverilog
if (INJECT_BUG && (mem_wstrb == 4'b0001 || ... || mem_wstrb == 4'b1000))
    ram[idx] <= mem_wdata;          // BUG: escribe los 4 bytes
```

Resultado:

```
Tests that catch it (1): sb
- sb: FAIL in sub-test 4; first trace difference:
  #61: RTL pc=0x800000fc insn=0x00211703 x14=0xffffa0a0 | Spike ... x14=0xffffefa0
```

**Solo 1 de 51 pruebas lo detecta.** ¿Por qué no `lb`, `lbu`, `st_ld` o `ld_st`, que
también usan bytes?

PicoRV32, en un `sb`, repite el byte en los 4 carriles de `mem_wdata` (`0xa0a0a0a0`).
Si la RAM escribe la palabra entera, **el byte que se quería escribir queda correcto**; lo
que se daña son sus **vecinos**. Una prueba que escribe un byte y lee el mismo byte pasa. Solo
falla una prueba que escribe un byte y luego lee los bytes de al lado. Eso hace `sb` en
el sub-test 4:

```
0x800000f8 0x00110123  sb  ...  -> mem 0x80001000 0xa0a0a0a0   (escribe 0xa0 en el byte 2)
0x800000fc 0x00211703  lh a4, 2(sp)                             (lee los bytes 2 y 3)
   RTL:   a4 = 0xffffa0a0   (el byte 3 también quedó en 0xa0: dañado)
   Spike: a4 = 0xffffefa0   (el byte 3 conserva 0xef)
```

**Qué aprender:**

1. **Cobertura.** Una regresión que "pasa todo" puede no detectar un bug real. Inyectar
   bugs a propósito (*mutation testing*) mide qué tan buena es la regresión.
2. **Dónde se ve el bug.** El `sb` en la traza RVFI se ve correcto: RVFI reporta lo que el
   **core** quiso escribir; el error está después, en la RAM. El síntoma aparece en un
   **load posterior**. En un SoC real (y en emulación) pasa lo mismo con bugs de la
   interconexión o del controlador de memoria: el core está bien, el dato que regresa no.
3. **La traza encuentra la primera diferencia.** PASS/FAIL solo dice "sub-test 4"; la
   comparación con Spike da la instrucción exacta y los dos valores.

Para repetirlo solo: `python3 scripts/run_suite.py --bug 1`.

## E4. La desviación real de FENCE

No es un bug inyectado: lo encuentra la prueba oficial `fence` sobre el PicoRV32 original.

```
fence  FAIL#5  ...  DIFF at #66: RTL pc=0x80000108 insn=0x0ff0070f x14=0x00000000
                                 | Spike pc=0x80000108 insn=0x0ff0070f
```

- La instrucción `0x0ff0070f` es `fence iorw, iorw` con el campo `rd = x14`.
- La especificación dice que en FENCE los campos `rd` y `rs1` se ignoran y no se escribe
  ningún registro. Spike no escribe nada.
- PicoRV32 escribe `x14 = 0`. La prueba había puesto `x14 = 0x77` y esperaba que siguiera
  igual.

**Causa en el RTL.** En `picorv32.v`, el decodificador copia siempre los bits `[11:7]` de la
instrucción a `decoded_rd`, también para FENCE, y la instrucción termina escribiendo 0 en
ese registro.

**Arreglo (verificado).** Una línea en el decodificador, después de
`decoded_rd <= mem_rdata_latched[11:7];` (cerca de la línea 882):

```verilog
if (mem_rdata_latched[6:0] == 7'b0001111)
    decoded_rd <= 0; // FENCE: rd field is ignored, no register is written
```

Con ese cambio `fence` pasa (410 ciclos, 95 instrucciones) y las demás pruebas siguen
igual. Este es el **ejercicio 1** de abajo: hazlo en tu copia y confirma con la regresión
completa que no rompiste nada.

---

## Ejercicios propuestos

1. **Arregla FENCE.** Aplica el cambio de E4 en `third_party/picorv32/picorv32.v`, corre
   `make test` y confirma 49/51 y `trace match 51/51`. Quita `fence` del diccionario
   `KNOWN` en `run_suite.py`.
2. **Un bug que sí se vea en el store.** Inyecta un bug en el core en lugar de la RAM (por
   ejemplo, que `sh` use `mem_wstrb=1111`). Agrega la comparación de stores a
   `compare()` (RVFI ya da `rvfi_mem_addr/wmask/wdata`; Spike da `mem 0x... 0x...`) y
   muestra que ahora la diferencia aparece en la instrucción del store.
3. **Prueba dirigida para E3.** Escribe `tests/sb_neighbors.S` con las macros de
   riscv-tests que escriba un byte y lea la palabra completa. Agrégala a la suite y
   comprueba que detecta el bug de E3 en el primer sub-test.
4. **Memoria lenta.** Agrega un parámetro `RAM_WAIT` a `test_soc.sv` que retrase
   `mem_ready` N ciclos. Mide el CPI de `add` con N = 0, 1, 3, 10. ¿Es lineal? ¿Por qué?
5. **Trampas.** Implementa un manejador mínimo (PicoRV32 usa `ENABLE_IRQ` y su propio
   vector, no `mtvec`) para que `ma_data` reporte FAIL limpio en lugar de quedarse
   detenido.
6. **Programas aleatorios.** Genera con Python secuencias aleatorias de instrucciones ALU
   (sin saltos ni memoria), compílalas con el mismo entorno y compara contra Spike. Es la
   idea de riscv-dv / generadores aleatorios de la industria.
7. **Otro core.** Cambia PicoRV32 por otro core pequeño con RVFI (por ejemplo, uno
   escrito por ti) y corre la misma suite: el testbench y el script no cambian.
