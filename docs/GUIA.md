# Guía: correr los riscv-tests oficiales en un core RTL y compararlo contra Spike

Esta guía explica cómo se verifica que un core RISC-V cumple la especificación usando dos
herramientas estándar de la industria:

- **riscv-tests**: la suite oficial de pruebas por instrucción (de la RISC-V International /
  UC Berkeley). Cada archivo prueba una instrucción con decenas de casos.
- **Spike**: el simulador de referencia de la ISA. Si el core y Spike ejecutan lo mismo,
  instrucción por instrucción, el core es correcto (para ese programa).

Aquí el core es **PicoRV32** simulado con **Verilator**. Si no has conectado nunca un core
RISC-V, empieza por [riscv-basic-soc](https://github.com/hackko/riscv-basic-soc).

Contenido:

1. Instalación y primer resultado
2. Anatomía de un riscv-test
3. El entorno mínimo (`env/`): PASS y FAIL a través de `tohost`
4. El SoC de pruebas y la interfaz RVFI
5. Spike y su log de commits
6. La comparación de trazas
7. Leer la tabla de resultados
8. Cómo depurar una prueba que falla (ejemplo real: `fence`)
9. Ver las ondas de una prueba
10. Correr con otras configuraciones del core
11. Cómo se relaciona con la verificación de un chip real
12. Problemas comunes

---

## 1. Instalación y primer resultado

Probado en Ubuntu 24.04 (nativo o WSL2).

```bash
git clone https://github.com/hackko/riscv-verilator-tests.git
cd riscv-verilator-tests
bash scripts/setup_ubuntu.sh       # apt + compila Spike en /opt/riscv (una vez, ~10 min)
make test
```

`make test` llama a `python3 scripts/run_suite.py`, que:

1. Compila el simulador de Verilator para la configuración pedida (`build/sim_b1_m0_bug0/`).
2. Compila las 51 pruebas (`rv32ui`: 43, `rv32um`: 8) a `build/tests/<prueba>.elf` y `.hex`.
3. Corre cada prueba en el RTL y en Spike, guardando las trazas en `build/logs/<config>/`.
4. Compara las trazas y muestra la tabla.

Resultado esperado (resumen):

```
PicoRV32: 48/51 PASS (3 known unsupported)   trace match vs Spike: 50/51
```

Opciones útiles:

```bash
python3 scripts/run_suite.py --only add sb mul     # solo algunas pruebas
python3 scripts/run_suite.py --no-spike            # sin Spike (solo PASS/FAIL del RTL)
python3 scripts/run_suite.py --barrel 0 --fastmul 1  # otra configuración del core
python3 scripts/run_suite.py --bug 1               # con el bug inyectado (EXPERIMENTOS.md)
```

## 2. Anatomía de un riscv-test

Abre `third_party/riscv-tests/isa/rv64ui/add.S` (las pruebas `rv32ui/*.S` solo incluyen
las de `rv64ui` y cambian el ancho a 32 bits):

```asm
RVTEST_RV64U
RVTEST_CODE_BEGIN
  TEST_RR_OP( 2,  add, 0x00000000, 0x00000000, 0x00000000 );
  TEST_RR_OP( 3,  add, 0x00000002, 0x00000001, 0x00000001 );
  TEST_RR_OP( 4,  add, 0x0000000a, 0x00000003, 0x00000007 );
  ...
  TEST_PASSFAIL
RVTEST_CODE_END
```

Cada `TEST_...` es un **sub-test** con un número. Las macros están en
`third_party/riscv-tests/isa/macros/scalar/test_macros.h`:

```c
#define TEST_RR_OP( testnum, inst, result, val1, val2 ) \
    TEST_CASE( testnum, x14, result,  li x11, val1;  li x12, val2;  inst x14, x11, x12; )

#define TEST_CASE( testnum, testreg, correctval, code... ) \
test_ ## testnum:            \
    li  TESTNUM, testnum;    \   // TESTNUM = gp (x3): número del sub-test actual
    code;                    \
    li  x7, correctval;      \
    bne testreg, x7, fail;       // si el resultado no es el esperado -> fail
```

Así se ve el sub-test 3 ya compilado (`riscv64-unknown-elf-objdump -d build/tests/add.elf`):

```
80000094 <test_3>:
80000094:  00300193   li   gp,3             # sub-test 3
80000098:  00100593   li   a1,1             # a1 = x11
8000009c:  00100613   li   a2,1             # a2 = x12
800000a0:  00c58733   add  a4,a1,a2         # a4 = x14 = 1 + 1   <- la instrucción probada
800000a4:  00200393   li   t2,2             # t2 = x7 = valor esperado
800000a8:  4a771a63   bne  a4,t2,8000055c   # distinto -> fail
```

La prueba se verifica sola: no necesita un modelo externo para decir PASS o FAIL. Lo único
que necesita es una forma de **avisar** el resultado; eso lo da el entorno.

Las pruebas usan muchos casos límite: desbordes (`0x7fffffff + 1`), signos, `x0` como
destino (debe seguir en cero), y variantes con 0, 1 o 2 `nop` entre instrucciones para
encontrar problemas de *bypass* en cores con pipeline.

## 3. El entorno mínimo (`env/`): PASS y FAIL a través de `tohost`

Las pruebas oficiales se compilan con un "entorno" que define `RVTEST_CODE_BEGIN`,
`RVTEST_PASS`, `RVTEST_FAIL`, etc. El entorno oficial (`env/p`) configura CSRs de modo
máquina (`mtvec`, `mstatus`...) y manejadores de trampas. **PicoRV32 no tiene esos CSRs**,
así que este repo trae uno mínimo en `env/riscv_test.h`:

| Macro | Qué hace aquí |
| --- | --- |
| `RVTEST_CODE_BEGIN` | Define `_start` y pone los 31 registros en 0 |
| `RVTEST_PASS` | `fence; li gp,1; tohost = 1; j .` |
| `RVTEST_FAIL` | `tohost = (gp << 1) \| 1; j .` (gp = número del sub-test que falló) |
| `RVTEST_DATA_BEGIN` | Crea las variables `tohost`/`fromhost` en la sección `.tohost` |

`env/link.ld` pone el código en `0x80000000` y `.tohost` en `0x80010000`.

**¿Por qué `tohost`?** Es la convención **HTIF** de Spike: Spike mira esa variable; si
recibe un número impar `(n << 1) | 1`, termina con código de salida `n` (0 = PASS). El SoC
de pruebas hace lo mismo en hardware: detecta una escritura en `0x80010000`. Así **el mismo
`.elf` corre sin cambios en los dos**, que es lo que permite comparar las trazas.

Un detalle que costó un bug: las macros de PASS/FAIL no pueden usar etiquetas numéricas
(`1:`, `2:`) porque las pruebas usan `1f`/`2f` alrededor de ellas. La prueba `fence_i`
salta a `2f` y con una etiqueta `2:` dentro de `RVTEST_FAIL` saltaba al lugar equivocado.
Por eso se usa `j .` (saltar a sí mismo).

Banderas de compilación (en `run_suite.py`):

```bash
riscv64-unknown-elf-gcc -march=rv32im_zicsr_zifencei -mabi=ilp32 -static -nostdlib \
    -nostartfiles -Ienv -Ithird_party/riscv-tests/isa/macros/scalar -T env/link.ld \
    third_party/riscv-tests/isa/rv32ui/add.S -o build/tests/add.elf
```

## 4. El SoC de pruebas y la interfaz RVFI

`rtl/test_soc.sv` es como el de `riscv-basic-soc` pero:

- RAM de 128 KiB en `0x80000000` cargada con `+firmware=`.
- Una escritura en `TOHOST` (`0x80010000`) termina la prueba (`done`, `tohost_value`).
- `CATCH_MISALIGN=1` y `CATCH_ILLINSN=1`: un acceso desalineado o una instrucción ilegal
  detienen el core (`trap`).
- Parámetros para experimentos: `BARREL_SHIFTER`, `ENABLE_FAST_MUL`, `INJECT_BUG`.
- Expone **RVFI**.

**RVFI** (RISC-V Formal Interface) es un conjunto de señales que PicoRV32 genera cuando se
compila con `+define+RISCV_FORMAL`. Por cada instrucción que termina (*retire*) da:

| Señal | Significado |
| --- | --- |
| `rvfi_valid` | Este ciclo terminó una instrucción |
| `rvfi_pc_rdata` | Su PC |
| `rvfi_insn` | Su código de 32 bits |
| `rvfi_rd_addr`, `rvfi_rd_wdata` | Registro destino y valor escrito |
| `rvfi_mem_addr`, `rvfi_mem_wmask`, `rvfi_mem_wdata` | Si fue store: dirección, bytes y dato |

`sim/tb.cpp` escribe una línea por instrucción en `build/logs/<config>/<prueba>.rtl.log`:

```
0x80000094 0x00300193 x3 0x00000003
0x80000098 0x00100593 x11 0x00000001
0x8000009c 0x00100613 x12 0x00000001
0x800000a0 0x00c58733 x14 0x00000002
0x800000a4 0x00200393 x7 0x00000002
0x800000a8 0x4a771a63
```

y al final una línea que lee el script:

```
RESULT status=PASS testnum=0 cycles=1899 instret=459
```

Correrlo a mano:

```bash
build/sim_b1_m0_bug0/Vtest_soc +firmware=build/tests/add.hex +log=/tmp/add.log
```

## 5. Spike y su log de commits

```bash
spike --isa=rv32im_zicsr_zifencei -m0x80000000:0x20000 --instructions=200000 \
      -l --log-commits --log=build/logs/b1_m0_bug0/add.spike.log build/tests/add.elf
echo $?          # 0 = PASS; n = falló el sub-test n
```

| Opción | Significado |
| --- | --- |
| `--isa=rv32im_zicsr_zifencei` | Mismas extensiones que se usaron al compilar |
| `-m0x80000000:0x20000` | 128 KiB de RAM en `0x80000000`, igual que el SoC |
| `--instructions=200000` | Límite: sin manejador de trampas, una excepción haría que Spike corriera para siempre |
| `-l` | Imprime cada instrucción y **las excepciones** |
| `--log-commits` | Agrega lo que escribió cada instrucción (registro y memoria) |

El mismo fragmento en el log de Spike:

```
core   0: 3 0x80000094 (0x00300193) x3  0x00000003
core   0: 3 0x80000098 (0x00100593) x11 0x00000001
core   0: 3 0x8000009c (0x00100613) x12 0x00000001
core   0: 3 0x800000a0 (0x00c58733) x14 0x00000002
core   0: 3 0x800000a4 (0x00200393) x7  0x00000002
core   0: 3 0x800000a8 (0x4a771a63)
```

El `3` es el nivel de privilegio (3 = modo máquina). Las primeras líneas, con PC
`0x00001000`, son la ROM de arranque de Spike y se ignoran. Con `-l` también aparecen
líneas sin el `3` (el desensamblado) y líneas `exception ...`; el script usa estas últimas
para saber si hubo una trampa.

Para depurar paso a paso: `spike -d --isa=rv32im_zicsr_zifencei -m0x80000000:0x20000 build/tests/add.elf`,
y dentro `until pc 0 0x800000a0`, `reg 0 a4`, Enter para avanzar, `q` para salir.

## 6. La comparación de trazas

`run_suite.py` convierte ambos logs a una lista de tuplas `(pc, instrucción, registro,
valor)` y las recorre a la vez:

```python
for i in range(min(len(rtl), len(spike))):
    if rtl[i] != spike[i]:
        return f"DIFF at #{i}: RTL ... | Spike ..."
```

Detalles:

- Las escrituras a `x0` no cuentan (en Spike no aparecen; en el RTL no hay registro).
- Spike puede ejecutar algunas vueltas más del `j .` final antes de ver `tohost`, por eso
  su traza puede ser más larga; lo que importa es que **todas** las instrucciones del RTL
  coincidan.
- Se compara el registro destino y su valor, no la memoria: un store sin error en el core
  pero con error en la RAM no se ve en el store, sino en el load que lo lee después
  (experimento E3).

Por qué esto es más fuerte que PASS/FAIL: una prueba puede pasar por casualidad (dos
errores que se cancelan, o un registro mal escrito que nadie revisa). La traza revisa
**cada** resultado intermedio y dice **en qué instrucción** está la primera diferencia.
Esta técnica se llama **co-simulación** o *lock-step comparison*; en la industria se hace
en línea (Spike o un modelo similar corre a la par del RTL) en lugar de comparar archivos.

## 7. Leer la tabla de resultados

```
test       PicoRV32   cycles  instr   CPI  Spike    trace
add        PASS         1899    459  4.14  PASS     match (459 instr)
```

| Columna | Significado |
| --- | --- |
| `PicoRV32` | `PASS`, `FAIL#n` (falló el sub-test n), `TRAP` (el core se detuvo), `TIMEOUT` |
| `cycles` / `instr` | Ciclos de reloj e instrucciones retiradas en el RTL |
| `CPI` | Ciclos por instrucción (PicoRV32 no tiene pipeline: ~4 en ALU, más en mul/div) |
| `Spike` | Resultado de la misma prueba en Spike |
| `trace` | `match (N instr)` o la primera diferencia |
| `<- known:` | Diferencia esperada y explicada (diccionario `KNOWN` en `run_suite.py`) |

Las 3 conocidas:

- **`fence` FAIL#5** — desviación real de PicoRV32 (sección 8).
- **`fence_i` TRAP** — PicoRV32 no implementa Zifencei. La prueba modifica su propio código
  y usa `fence.i` para que el core lo vea. Spike la pasa. La traza coincide hasta la
  instrucción 52, que es justo el `fence.i`.
- **`ma_data` TRAP** — loads y stores desalineados. PicoRV32 hace trampa
  (`CATCH_MISALIGN`) y Spike, en su configuración por defecto, también; la traza coincide
  y los dos se detienen en la misma instrucción. Con un manejador de trampas que emule el
  acceso, la prueba pasaría.

## 8. Cómo depurar una prueba que falla (ejemplo real: `fence`)

```
fence      FAIL#5   ...  PASS   DIFF at #66: RTL pc=0x80000108 insn=0x0ff0070f x14=0x00000000
                                              |  Spike pc=0x80000108 insn=0x0ff0070f
```

Paso a paso, como se haría con cualquier falla:

1. **¿Qué sub-test?** `FAIL#5` → busca `TEST_CASE( 5,` en
   `third_party/riscv-tests/isa/rv64ui/fence.S`:

   ```asm
   # fence iorw, iorw with rd = a4
   TEST_CASE( 5, a4, 0x77,  li a4, 0x77; .word 0x0ff0070f; )
   ```

2. **¿Qué dice la traza?** En la instrucción 66 (`pc=0x80000108`, código `0x0ff0070f`), el
   RTL escribió `x14 = 0` y Spike no escribió ningún registro.
3. **Decodifica la instrucción.** `0x0ff0070f` = opcode `0001111` (MISC-MEM, FENCE),
   `rd` = bits 11:7 = `01110` = x14 (a4), `funct3` = 0, `rs1` = 0, pred/succ = `iorw`.
   Es un `fence` normal con el campo `rd` distinto de cero.
4. **¿Qué dice la especificación?** En FENCE los campos `rd` y `rs1` no se usan; deben
   ignorarse (están reservados para extensiones futuras) y **ningún registro se escribe**.
5. **Conclusión.** PicoRV32 trata FENCE como una instrucción que escribe `rd` con 0. Es una
   desviación del core, no un error de la prueba ni de Spike. Si tu compilador siempre pone
   `rd=0` en los fence, nunca la vas a ver; un código binario de otra herramienta sí.
6. **Siguiente paso real:** reportarlo (issue) con la prueba mínima, o arreglarlo en el
   decodificador de `picorv32.v` y repetir la regresión completa.

Comandos útiles para cualquier falla:

```bash
sed -n 60,70p build/logs/b1_m0_bug0/fence.rtl.log
grep "3 0x80000108" build/logs/b1_m0_bug0/fence.spike.log
riscv64-unknown-elf-objdump -d build/tests/fence.elf | grep -B4 -A2 "80000108:"
```

## 9. Ver las ondas de una prueba

```bash
make sim TRACE=1                                         # build/sim_b1_m0_bug0_vcd/
build/sim_b1_m0_bug0_vcd/Vtest_soc +firmware=build/tests/sb.hex +log=/tmp/sb.log +vcd=build/sb.vcd
gtkwave build/sb.vcd
```

Señales útiles: `rvfi_valid`, `rvfi_pc_rdata`, `rvfi_insn`, `rvfi_rd_addr`,
`rvfi_rd_wdata`, y del bus `cpu.mem_addr`, `cpu.mem_wstrb`, `cpu.mem_wdata`. Busca el
PC de la línea de la traza que te interesa y mira qué pasó en el bus en los ciclos
anteriores.

## 10. Correr con otras configuraciones del core

Cada configuración se compila en su propio directorio (`build/sim_b<BARREL>_m<FASTMUL>_bug<BUG>`):

```bash
python3 scripts/run_suite.py --barrel 0           # shifter de 1 bit por ciclo
python3 scripts/run_suite.py --fastmul 1          # multiplicador de 1 ciclo
python3 scripts/run_suite.py --bug 1              # bug en el sistema de memoria
make experiments                                  # todo lo anterior + reporte
```

La funcionalidad no debe cambiar con `--barrel` y `--fastmul` (mismas 48/51, mismas
trazas); solo cambian los ciclos. Con `--bug 1` algo debe fallar. Ver
[EXPERIMENTOS.md](EXPERIMENTOS.md).

## 11. Cómo se relaciona con la verificación de un chip real

| Este repo | En un equipo de verificación de CPUs |
| --- | --- |
| riscv-tests | Suites de cumplimiento de la ISA (riscv-tests, riscv-arch-test, ACT) |
| Spike | Modelo de referencia (Spike, Sail, o un ISS propio) corriendo en *lock-step* |
| RVFI | Interfaz de trazas del RTL hacia el checker |
| Comparación de archivos | Co-simulación en línea: se detiene en la primera diferencia |
| `KNOWN` | Lista de excepciones (*waivers*) revisadas y justificadas |
| `--barrel`, `--fastmul` | Regresión sobre varias configuraciones del IP |
| Bug inyectado (E3) | *Mutation testing*: medir si la regresión detecta errores |
| Generadores aleatorios | (siguiente paso) riscv-dv o similar generan programas aleatorios y se comparan igual |

En emulación (ZeBu, Palladium, Veloce) se usa la misma idea: el diseño corre millones de
instrucciones; cuando algo falla, se toma la traza de ese punto, se reproduce en simulación
y se convierte en una prueba dirigida para la regresión.

## 12. Problemas comunes

| Síntoma | Causa probable |
| --- | --- |
| `Spike not found` | Corre `bash scripts/setup_ubuntu.sh` o revisa `which spike` |
| Todas las pruebas `TIMEOUT` en el RTL | El `.hex` no empieza en `0x80000000`: revisa `env/link.ld` |
| `fence_i` no compila | Falta `_zifencei` en `-march` |
| `DIFF at #0` en todas | Cambió el formato del log de Spike; revisa `SPIKE_RE` en `run_suite.py` |
| Spike corre para siempre | Faltó `--instructions=`: después de una excepción, sin manejador, salta a `mtvec=0` |
| Errores de Verilator en `dump(...)` ambiguo | Versiones nuevas de Verilator: el tiempo debe ser `uint64_t` (ya está corregido en `tb.cpp`) |
