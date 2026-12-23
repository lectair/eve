# eve · The Eve Language Specification

**Write forward. Think freely.**

Lucas Klein · 22 de diciembre de 2026 · v0.1 · Especificación de implementación

eve es un lenguaje de programación para modelos de lenguaje. Su objetivo es reducir el coste total de construir y modificar software correcto. La idea central es que el modelo pueda seguir escribiendo hacia delante mientras cambia cualquier parte del programa ya escrito.

**Revisión 6 · 23 de diciembre de 2026 · eve v0.1 interpretado.** Tras el hito 4, una evaluación externa independiente confirmó el intérprete y encontró dos límites concretos: la iteración `while` obliga a generar índices y longitudes, y un error local en una función independiente impedía ejecutar `main`. El hito 4.5, intercalado entre los hitos 4 y 5, añade `for`/`in`, los escalares `min`, `max` y `abs`, las agregaciones `sum`, `any` y `all`, y separa la validación global de `check` de la validación alcanzable de `run`. No se renumeran los siete hitos. Se conservan A01–A20 y B01–B09. Se añaden A21–A28.

**Revisión 5 · 23 de diciembre de 2026 · eve v0.1 interpretado.** Se fija la separación entre el grafo editable y la ejecución (§8.4). Se distinguen cuatro costes (§6.1) y se adelanta la evaluación de compilación nativa al roadmap experimental (§7.1). Se conservan la gramática, la interfaz pública, los siete hitos y los casos A01–A20 y B01–B09. Define el comportamiento que se debe construir. La implementación y las mediciones de rendimiento siguen pendientes.

**Revisión 4.** Se mantienen el lenguaje y los hitos. Se precisan los reintentos, la separación de borradores y vistas por cliente, el origen de cada lectura y la validación del transporte. Las regresiones se prueban dentro de los casos existentes.

**Revisión 3.** Los §§13–14 añaden entrada tipada desde el anfitrión, separación entre disco y sesión, protección ante escrituras obsoletas y recibos de reintento. Los tres primeros hitos permanecen iguales.

### Para empezar hoy

1. Leer la demostración del §1 y convertirla en la primera prueba del §12. Implementar únicamente el recorrido necesario para que funcione con distintas entradas.
2. Seguir los hitos del §5. Consultar el §8 para decidir qué texto es válido y cómo ejecutar una instantánea (§8.4), el §9 para cambios y sesiones y el §10 para las cinco capacidades nuevas.
3. Usar el §11 como contrato entre el motor y los agentes. Antes de declarar completa la versión, pasar los casos del §12 y §14.3 y registrar las mediciones del §6.

**Alcance.** v0.1 interpreta un archivo por programa y acepta fragmentos de edición en una sesión local. Incluye la biblioteca mínima de colecciones, lectura L0–L3, revisiones y herramientas locales. Las metas de rendimiento, fechas, ejemplos marcados v0.2 y el roadmap son orientativos. Los §§8–14 concretan las reglas de v0.1 y prevalecen frente a ejemplos abreviados. Los términos «debe» y «rechazar» indican requisitos comprobables.

**Qué queda fijado.** Sintaxis observable, resultados, errores, ausencia de efectos durante edición, protección de revisiones, portabilidad de la fuente y coste medido de extremo a extremo. El implementador puede elegir estructuras de datos, índices, cachés, librerías auxiliares y organización de clases. Debe documentar cualquier incompatibilidad antes de cambiar una regla pública. Registrar versión, motivo, ejemplo anterior, comportamiento nuevo y prueba de regresión. Una duda sin resolver produce un diagnóstico localizado. Nunca se inventa una respuesta en nombre del autor.

## 1. La primera demostración

Guardar este caso como `examples/forward.eve`. El modelo escribe la llamada antes de definir la función, reserva un hueco, lo resuelve y después corrige una decisión sin repetir la función.

```eve
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    ?formula

resolve formula
    return a + b

replace calculate.return = a * b
```

| Punto de lectura | Resultado esperado |
|---|---|
| Al terminar main | Referencia pendiente a calculate. El editor acepta continuar. |
| Al terminar calculate | Queda el hueco formula. Ejecutar main debe fallar con un diagnóstico localizado. |
| Tras resolve | main devuelve 10. |
| Tras replace | main devuelve 24. |
| Tras consolidar, guardar y volver a cargar | main sigue devolviendo 24. |

La corrección cambia el programa para la siguiente ejecución. Nunca vuelve a ejecutar efectos anteriores. El archivo consolidado contiene solo las definiciones vigentes.

```eve
fn main()
    return calculate(6, 4)

fn calculate(a, b)
    return a * b
```

**Primer hito.** Conseguir que los dos archivos devuelvan 24 con un intérprete propio, sin LLM, sin red y sin una base de datos previa. Después implementar el resto de v0.1.

## 2. Principios y arquitectura

1. **Inteligencia por token.** Eliminar repeticiones cuando la máquina pueda reconstruir la información con precisión. Medir el coste de lectura, escritura, errores y reintentos.
2. **Generación continua.** Aceptar cambios posteriores, declaraciones adelantadas y decisiones pendientes.
3. **Contexto bajo demanda.** Leer desde una vista general hasta la implementación exacta, sin cargar por defecto todo el historial.
4. **Semántica precisa.** Mantener el orden de los efectos y distinguir lo desconocido de lo incorrecto.
5. **Extensibilidad e independencia.** Poder cambiar de modelo, extender herramientas y ejecutar el resultado sin IA.

| Representación | Responsabilidad |
|---|---|
| Write | Texto compacto de declaraciones y operaciones de edición emitidas en secuencia. |
| Core | Grafo semántico de la revisión actual. Almacena símbolos, tipos, cuerpos, referencias, ámbitos, dependencias, huecos y origen en el texto. |
| Read | Vistas del grafo para modelos y personas. Incluye exportación completa, estable y recargable. |

Los archivos `.eve` son portables y versionables en Git. Al cargarlos se reconstruye el grafo, que pasa a ser la autoridad de la sesión. La base local conserva revisiones, índices e historial. Una exportación consolidada se puede ejecutar por sí sola. El historial y los identificadores privados no se incluyen en el contexto ordinario del modelo.

### 2.1. De la edición a la ejecución

Write, Core y Read se mantienen. El intérprete consume una vista ejecutable interna derivada de Core. Puede compartir los nodos ya validados y sus enlaces si permanecen estables durante la ejecución. Esta frontera permite cambiar cómo se ejecuta una función sin duplicar la resolución de símbolos ni añadir trabajo al modelo.

eve v0.1 combina funciones, control imperativo y transformaciones de datos sobre registros inmutables. La notación de punto de las colecciones no introduce clases ni despacho dinámico. Los métodos definidos por el usuario, las extensiones de tipos y las interfaces estructurales quedan como opciones de diseño posteriores. Antes de adoptarlas, comparar su utilidad y coste en tokens frente a funciones y composición. Ningún ejemplo de versiones futuras modifica la gramática del §8.1.

## 3. Semántica de v0.1

### Declaraciones y ejecución

- El punto de entrada es `main()`. Las funciones y registros se resuelven por nombre en su ámbito, aunque aparezcan después de su uso.
- Los cuerpos se ejecutan en orden. Las dependencias entre declaraciones no autorizan reordenar lecturas, escrituras o llamadas con efectos. Las ediciones se aplican antes de ejecutar.
- El núcleo inicial admite funciones, parámetros, variables locales, retorno, aritmética, comparaciones y condicionales. Completar v0.1 con registros, listas, iteración `while` y `for`, y operaciones de colección.
- Admitir declaraciones compactas como `double(x) = x * 2` y registros como `User(id:Int, name:Str, active:Bool)`. Ambas formas se normalizan internamente.
- Preferir datos inmutables por defecto. Posponer la mutación compartida. Rechazar ciclos de inicialización sin un orden válido. Distinguirlos de las llamadas recursivas.

### Edición estructural

| Operación | Efecto |
|---|---|
| `replace calculate.return = a * b` | Sustituye la expresión de retorno seleccionada. |
| `extend User age:Int` | Añade un campo y vuelve a comprobar constructores y usos. |
| `rename User.name -> fullName` | Actualiza referencias enlazadas al mismo campo. |
| `remove User.address` | Elimina el campo si no deja usos incompatibles al confirmar el cambio. |
| `?source` y `resolve source` | Reservan y completan un bloque pendiente. |
| `begin` y `commit` | Agrupan varias operaciones en una revisión atómica. |

Los destinos de edición se resuelven contra la revisión vigente. Deben identificar una sola entidad. Si hay dos retornos posibles, se ofrecen selectores más precisos y se conserva la revisión anterior. El motor nunca elige arbitrariamente. Una declaración puede usar un símbolo futuro. Para editarlo, su declaración debe existir ya.

Cada entidad tiene un identificador interno estable durante las ediciones. El modelo utiliza nombres por defecto. Renombrar un símbolo conserva su identidad y deja intactos homónimos, literales y formatos externos. Un cambio de esquema persistido requiere un mapeo o migración explícitos.

Una operación aislada abre una transacción implícita. Dentro de un bloque pueden existir incompatibilidades transitorias. Si al confirmar persiste un conflicto, se descarta el bloque completo y se devuelve un diagnóstico. Los huecos explícitos pueden guardarse en borradores. Deshacer una edición restaura código, nunca revierte efectos externos ya ejecutados.

### Tipos y diagnósticos

Inferir tipos a partir de valores, operadores, argumentos y usos. Comenzar por Int, Bool, Str, listas homogéneas y registros. Pedir una anotación solo cuando falte información relevante o el autor quiera fijar una interfaz. No resolver una ambigüedad mediante una conversión silenciosa.

```eve
count = 25
active = true
prices = [10, 20, 30]
double(x) = x * 2
```

Tras cada unidad sintáctica completa, revisar el nodo afectado y sus dependientes. El modelo recibe información cuando consulta al entorno o cuando el canal de generación admite feedback. Un flujo de texto unidireccional puede seguir escribiendo sin recibirlo.

| Estado | Consecuencia |
|---|---|
| Pendiente | Guardar el borrador y permitir consultas. Bloquear la ejecución que dependa de ese elemento. |
| Error | Localizar el conflicto y rechazar la edición incompatible. Un error local de una función inalcanzable no impide ejecutar otra entrada válida. |
| Resuelto | Permitir ejecutar si todas las dependencias alcanzables están resueltas. |

El diagnóstico incluye código, destino, causa y, si procede, valor esperado y recibido. Ejemplo: `E12 checkout.total expected=Int received=Str source=Order.price`. El chequeo completo previo a distribuir el programa exige resolver todos los pendientes obligatorios.

### Lectura y contexto

| Nivel | Contenido |
|---|---|
| L0 | Módulos, entidades principales y relaciones entre ellos. |
| L1 | Firmas, campos y tipos inferidos. |
| L2 | Operaciones relevantes, dependencias y flujo de datos. |
| L3 | Implementación íntegra de la selección. |

Consultas previstas: `show User`, `uses User.email`, `depends checkout`, `impact remove User.address`, `pending`, `read Auth level 1` y `context change User.email`. Cada respuesta identifica la revisión y señala si se han omitido resultados. Los niveles se derivan del grafo. Cualquier resumen probabilístico futuro se etiquetará por separado.

## 4. Segundo caso de aceptación

```eve
fn ranking(users:User[])
    return users.filter(.active).sort(.score).take(10)

User(id:Int, name:Str, score:Int, active:Bool)

begin
    replace ranking.sort = sort(.score, desc)
    replace ranking.take = take(20)
    rename User.score -> points
commit
```

La vista consolidada debe contener `users.filter(.active).sort(.points, desc).take(20)`. Probar con dos usuarios activos de 5 y 9 puntos y uno inactivo de 12. Deben salir primero 9 y después 5. Con 21 activos deben salir 20. Si existe otro registro con campo score debe conservarlo. Si el destino points ya existe, el fallo debe cancelar las tres ediciones.

### 4.1. Edición mínima sobre código existente

**Decisión de v0.1.** Incorporar `insert` antes y después de una sentencia. Reutilizar `replace` para editar argumentos. Mantener una sola forma de expresar cada cambio hasta medir el beneficio de añadir atajos.

```eve
Row(active:Bool, score:Int)

fn normalize(rows:Row[])
    valid = rows.filter(.active)
    return valid.take(10)

insert normalize.after(valid)
    ordered = valid.sort(.score, desc)

replace normalize.return = ordered.take(20)
```

El destino `after(valid)` es la sentencia que define la variable local valid dentro de normalize. `before(valid)` funciona igual por el otro lado. El bloque insertado respeta el ámbito y la indentación del destino. Si hay varias coincidencias, el motor pide un selector preciso. Una inserción tras un retorno incondicional falla por código inalcanzable. Si se edita una revisión antigua, comprobar la revisión de base antes de aplicar el cambio. Para varias inserciones contiguas, emitir un único bloque en el orden deseado.

| Necesidad | Forma propuesta | Límite |
|---|---|---|
| Cambiar una llamada corta | `replace ranking.take = take(20)` | Sustituye la operación completa. |
| Cambiar un argumento posicional | `replace ranking.take.args[0] = 20` | Índice desde cero. Error si el argumento no existe. |
| Cambiar o añadir un argumento con nombre | `replace fetch.get.args.timeout = 10s` | Solo si la firma acepta timeout. La duración es ilustrativa de la futura biblioteca. |

El selector de llamada debe ser único dentro de la función. Cada operación conserva las demás expresiones, su orden y sus efectos. Un argumento nombrado existente se reemplaza una sola vez. No introducir por ahora `set`, `prepend` o `append` como verbos de edición. Por ejemplo, `set ranking.take = 20` confunde el resultado de la llamada con su argumento. Para una llamada corta puede ser más económico reemplazarla entera.

**Pruebas de aceptación.** Con filas activas de puntuación 5 y 9 y otra inactiva de 12, normalize devuelve las de 9 y 5 en ese orden. Un cambio de límite a 1 conserva la de 9. Dos llamadas take sin desambiguar deben dejar intacto el programa. Una corrección fallida dentro de una transacción revierte también sus inserciones.

**Medición exploratoria.** Para el cuerpo original de ranking, reescribir `replace ranking.return = users.filter(.active).sort(.score).take(20)` ocupa 68 caracteres. La sustitución de take ocupa 31 y el atajo set ocuparía 21. Son caracteres de un ejemplo, no tokens ni una prueba de ahorro general. Medir también el coste de enseñar cada selector y de corregir errores.

### 4.2. Fibonacci y el límite de las abstracciones

```eve
fn main()
    return fibonacci(10)

fn fibonacci(n)
    if n <= 0
        return []
    seq = [0, 1]
    while seq.len < n
        seq = seq.append(seq[-1] + seq[-2])
    return seq.take(n)
```

En v0.1 se debe permitir reasignar una variable local sin mutar el valor anterior. Los índices negativos cuentan desde el final y un acceso fuera de rango da error. append devuelve una lista ampliada. Evitar copiar la lista completa en cada vuelta cuando exista una optimización segura. La sintaxis de bucles y listas se fija en el §8.

Aceptar entradas −1, 0, 1, 2 y 10. Los resultados son `[]`, `[]`, `[0]`, `[0,1]` y `[0,1,1,2,3,5,8,13,21,34]`. El ejemplo no necesita huecos ni parches. Si una solución se puede expresar directamente, emitirla una sola vez.

Para v0.2, experimentar con una operación general de generación a partir de estado. Fibonacci mantiene el par de términos consecutivos. Una API paginada mantiene la posición y la condición de fin. Comparten la idea de producir por pasos, pero las peticiones incluyen fallos y efectos externos. Posponer una sintaxis especial de secuencias hasta tener más usos y una comparación de costes.

### 4.3. Biblioteca estándar desde el diseño inicial

El núcleo debe resolver nombres de biblioteca, comprobar argumentos y componer operaciones sin conocer el dominio de cada módulo. La vista L1 muestra solo las firmas utilizadas. Reservar la carga de documentación y ejemplos para las consultas que los necesiten. Implementar primero listas con len, append, filter, map, sort, take, sum, any y all. Los escalares min, max y abs forman parte del núcleo y no requieren importación. Añadir adaptadores especializados de manera independiente.

**Objetivo de diseño para v0.2.** Este ejemplo propone una API de biblioteca, todavía sin implementación. El transporte de pruebas simula una API con productos de campos id, title, priceCents y stock. Los precios se expresan en céntimos enteros.

```eve
Product(id:Int, title:Str, priceCents:Int, stock:Int)

fn main()
    products = http.paginate(
        "https://mock.example/products",
        items: .products,
        offset: "skip",
        total: .total,
        limit: 30,
        as: Product[]
    )
    result = products.filter(.stock > 0).sort(.priceCents).take(10)
    json.write("products.json", result)
```

El parámetro offset identifica el nombre de la clave de consulta, no una variable sin declarar. El adaptador solicita skip y limit, valida las filas y devuelve una colección lógica de productos. Tratar HTTP, JSON, duración y la conversión de datos externos como biblioteca. Mantener el núcleo ejecutable sin red. En v0.1 comprobar la selección sobre listas locales.

**Reglas del adaptador de prueba**

1. Comenzar en cero. Validar el desplazamiento recibido y un total no negativo y estable. Avanzar por la cantidad de filas recibidas antes del filtrado, aunque la página sea corta.
2. Terminar al alcanzar exactamente el total. Fallar si hay una página vacía prematura, posición repetida, exceso de filas, cambio de total o límite de páginas agotado. Un total estable por sí solo no garantiza que los datos no cambien entre peticiones.
3. Acotar tiempo y número de intentos. Reintentar únicamente lecturas seguras ante fallos transitorios. Un fallo definitivo no debe sustituir un archivo válido por resultados parciales. Validar antes de publicar y utilizar reemplazo atómico cuando lo permita el almacenamiento.
4. Filtrar antes de seleccionar. El orden es estable en empates. Recorrer todas las páginas para encontrar los diez más baratos, salvo que el servidor garantice un orden suficiente. Si hay menos de diez disponibles, devolverlos todos.

**Una optimización útil sin añadir sintaxis.** En una colección de evaluaciones puras, `sort(clave).take(k)` puede conservar solo los k mejores candidatos con su orden original para desempatar. Si la entrada se procesa por páginas, se evita materializar el catálogo completo. Mantener la versión simple como referencia y activar la optimización solo tras contrastar resultados y coste. Los efectos y errores observables deben conservarse.

**Ensayo de diseño, 22 de diciembre de 2026.** Un modelo de referencia en Python comparó selección incremental y ordenación completa sobre 500 catálogos de 0 a 499 filas, con páginas de tamaño variable, empates y productos sin stock. Las salidas coincidieron. Se rechazaron cuatro entradas anómalas de paginación y se comprobaron los cinco resultados de Fibonacci. Se usó una semilla fija de 42, páginas de hasta 30 y un tope de 100 peticiones. No se ejecutó código eve ni se probaron HTTP real, reintentos o escritura en disco.

**Criterio de incorporación.** Antes de ampliar la biblioteca, comparar la versión explícita y la abreviada en varias tareas. Contar la firma, ejemplos necesarios, código generado, reintentos y casos límite. Si el ahorro depende de esconder una decisión importante, mantenerla como parámetro explícito. Para estimar frecuencia real hará falta una muestra de tareas representativas. Estos casos solo permiten priorizar prototipos.

### 4.4. Hito 4.5: iteración, agregación y ejecución aislada

El hito 4.5 reduce tokens de generación y permite que agentes independientes dejen funciones incompletas o inválidas sin bloquear una entrada ya válida. No sustituye al hito 5.

```eve
fn total(values:Int[])
    result = 0
    for value in values
        result = result + value
    return result
```

```eve
fn total(users:User[])
    return users.filter(.active).map(.score).sum()

User(active:Bool, score:Int)
```

```eve
fn longest(events:Int[])
    current = 0
    best = 0
    for event in events
        if event >= 3
            current = current + 1
            best = max(best, current)
        else
            current = 0
    return best
```

Aceptar `[]` → 0, `[3]` → 1, `[3,4,0,3,3,3]` → 3, `[2,2]` → 0 y `[5,4,0,3]` → 2. No añadir `break`, `continue`, `range`, comprensiones ni más métodos de colección en este hito.

```eve
fn main()
    return 42

fn unfinished()
    return 1 + true
```

`check` informa el error de `unfinished` y falla. `run` ejecuta `main` y devuelve 42. El mismo criterio vale para un hueco independiente. Un error alcanzable, un hueco alcanzable o una edición estructural inválida siguen impidiendo `run`.

```eve
fn main()
    return twice(3)

fn twice(n)
    return n + n

fn other()
    return twice("x")
```

`check` detecta el uso monomorfo incompatible. `run` infiere solo `main` y `twice` y devuelve 6.

## 5. Herramientas y plan de implementación

**Identidad.** Lenguaje y CLI `eve`, extensión `.eve`, compilador futuro `evec`, servidor de lenguaje `eve-lsp`. Ejemplos de archivos: `main.eve`, `engine.eve`, `agent.eve`. Reservar `eve.toml` para configuración y `eve.lock` para dependencias resueltas.

**Stack inicial.** Python como lenguaje del intérprete, gramática EBNF, Lark, AST propio, representación intermedia basada en grafos, inferencia de tipos propia, SQLite para sesiones, CLI y JSON-RPC para agentes. Pytest y pruebas generativas. Evitar ejecutar el texto de eve mediante eval de Python. MCP puede añadirse después.

| Orden | Entrega | Criterio de aceptación |
|---|---|---|
| 1 | Gramática, parser y AST | Leer el primer ejemplo y conservar ubicaciones para diagnósticos. |
| 2 | Intérprete y símbolos | Ejecutar la versión consolidada con referencias adelantadas. |
| 3 | Grafo, huecos y edición | Superar las cinco etapas del primer ejemplo. |
| 4 | Tipos, registros, colecciones y bucles | Detectar usos incompatibles y completar ranking y Fibonacci. |
| 4.5 | Iteración for, escalares mínimos, agregaciones y aislamiento de ejecución | Recorrer listas sin índices, agregar colecciones y ejecutar main aunque otra función independiente sea inválida. |
| 5 | Transacciones, consolidación y persistencia | Probar insert y cambios de argumentos, superar el conflicto de ranking y recuperar la sesión sin duplicar operaciones. |
| 6 | Consultas y CLI | Consultar L0–L3, dependencias e impacto sin enviar archivos completos. |
| 7 | Integración y medición | Comparar tareas idénticas con y sin edición estructural. |

Los plazos iniciales de 3–5 días para la demostración y 7–14 para el prototipo no incluyen necesariamente toda la conformidad de esta revisión. La prioridad es cerrar el primer caso de aceptación antes de ampliar el alcance.

### Interfaz de comandos

```sh
eve run examples/forward.eve
eve check main.eve
eve context main.eve --symbol ranking --level 1
eve graph main.eve
eve open main.eve --json
# Sustituir S y las revisiones por los valores recibidos
eve patch main.eve changes.eve --session S --base 7 --op p1
eve diff main.eve --session S
eve undo main.eve --session S --base 8 --op u1
```

Empezar por run y check. Incorporar context, graph, patch, diff y undo al completar el núcleo. Reservar new, init, build, test, fmt, clean, version, inspect, verify y los comandos de paquetes add, remove, install, update y publish para las herramientas correspondientes.

Organización sugerida: `grammar/`, `src/eve/parser/`, `src/eve/core/`, `src/eve/operations/`, `src/eve/runtime/`, `src/eve/context/`, `src/eve/diagnostics/`, `src/eve/stdlib/`, `src/eve/cli/`, `examples/`, `tests/` y `benchmarks/`. El núcleo gestiona símbolos, tipos, dependencias y revisiones. Las herramientas consumen la misma API que el intérprete.

**Dependencias de los hitos.** En el hito 1 reservar nodos de recuperación. En el 3 fijar la identidad de símbolos y revisiones. En el 5 completar recuperación, acciones de reparación e inferencia de efectos. En el 6 entregar primer, deltas y paridad CLI/API. El hito 7 comprueba el §12.

## 6. Cómo comprobar si eve aporta valor

Medir **coste total por tarea correctamente resuelta**. Dividir el coste de todos los intentos, incluidos fallos, entre las tareas correctas. Registrar por separado tokens de entrada, salida y razonamiento disponibles, reintentos, herramientas, tiempo y regresiones. Incluir el coste de enseñar la sintaxis al modelo.

Comparar Python y TypeScript con herramientas normales y con edición semántica, eve con el núcleo mínimo y eve completo. Añadir Rust en tareas comparables. Usar los mismos modelos, requisitos, presupuestos, pruebas externas y varios intentos. Separar creación, modificación, depuración y navegación. Medir también qué ocurre al desactivar cada función de eve.

| Hipótesis inicial | Objetivo frente a la referencia |
|---|---:|
| Tokens de generación | −40 % |
| Contexto para modificar proyectos | −70 % |
| Tokens de modificaciones estructurales | −80 % |
| Coste por tarea correcta | −40 % |
| Tiempo hasta una solución válida | −30 % |
| Tasa de resolución | +15 % relativo |
| Regresiones | −30 % |

Son metas experimentales. Priorizar una mejora repetible en coste por tarea sin degradar la corrección. Si una ventaja procede de las herramientas, documentarlo para decidir qué debe pertenecer al lenguaje.

### 6.1. Escribir, leer, iterar y ejecutar

El criterio principal sigue siendo el coste total por tarea correcta. Medir estas cuatro dimensiones por separado evita que una mejora de una oculte una regresión de otra.

| Dimensión | Medida mínima |
|---|---|
| Escritura | Tokens generados en la solución, ediciones y reintentos. |
| Lectura | Tokens consumidos por el primer, vistas, deltas, herramientas y errores. |
| Iteración | Tiempo desde entregar un cambio hasta el diagnóstico y, por separado, hasta el resultado de la prueba. Incluir materialización y arranque cuando los haya. |
| Ejecución | Tiempo del programa ya preparado, memoria máxima y tamaño de entrada. Informar por separado del coste de preparar o compilar el programa. |

En el hito 7 usar los casos existentes. Comparar un proceso de CLI recién iniciado con una sesión persistente. Medir una sustitución local que conserva la firma y otra que invalida dependientes. Incluir un trabajo repetido de colecciones. Registrar máquina, versión, datos, número de repeticiones, mediana y p95. Si el mismo análisis se hizo al confirmar el parche, incluir ese tiempo en la iteración. No presentar una simple consulta de caché como validación completa.

Como referencia exploratoria, aspirar a menos de 10 ms de mediana para el análisis de un cambio local pequeño en sesión caliente, con programa y equipo identificados. Es una hipótesis para orientar perfiles de rendimiento, no un requisito de aceptación ni un resultado medido. No sacrificar corrección, portabilidad o claridad para alcanzar esa cifra.

## 7. Evolución compatible

| Versión | Capacidades previstas | Base que se conserva |
|---|---|---|
| 0.2 | Prototipos de paginación HTTP, JSON y generación de secuencias. Inspección, procedencia de valores, reproducción controlada, abstracciones de dominio e interoperabilidad. | Identidades, grafo y revisiones. |
| 0.3 | Explorar variantes paralelas con `explore`, presupuestos, aislamiento y evaluación independiente. | Revisiones separadas y pruebas reproducibles. |
| 0.4 | Investigar algoritmos con `solve`, restricciones y mediciones. Congelar la implementación elegida. | Ejecución independiente del modelo. |
| 0.5 | Especializar tareas recurrentes mediante `specialize`, ejemplos verificados y retorno al modelo en casos desconocidos. | Comparación con casos reservados y versión anterior recuperable. |
| 0.6 | Migración, mantenimiento, adaptación al hardware, memoria de decisiones y análisis de causas. | Dependencias, trazas y cambios atómicos. |
| 1.0 | Consolidar los destinos de ejecución validados en §7.1 y evaluar WebAssembly, paquetes, LSP, colaboración entre agentes, especificaciones multimodales y verificación avanzada opcional. | Semántica versionada y formatos portables. |

Separar siempre la inteligencia empleada en diseño, compilación, pruebas, ejecución y mantenimiento. Una versión congelada debe poder seguir funcionando sin invocar un modelo cuando su implementación no lo requiera. Las futuras optimizaciones se validarán fuera del alcance de edición del agente que las propone.

### 7.1. Evolución del motor sin modificar el lenguaje

Esta línea complementa el roadmap anterior. Las versiones son ventanas de investigación. Avanzar solo cuando haya una mejora útil en cargas reales y paridad con el intérprete.

| Versión | Decisión de ejecución |
|---|---|
| 0.1 | Intérprete propio en Python sobre nodos validados. check analiza, run ejecuta. Reservar build. |
| 0.2 | Perfilar arranque, análisis, preparación, llamadas y colecciones. Optimizar el cuello de botella medido. Evaluar bytecode o un motor en Rust solo si lo justifica el perfil. |
| 0.3 | Probar compilación nativa incremental por función en un subconjunto. Cranelift es un candidato. Medir edición a resultado y coste de enlazado, incluyendo el primer arranque. |
| 0.4 | Si la prueba compensa, ofrecer eve build para un destino documentado y reutilizar artefactos válidos. Mantener eve run para iteración inmediata. |
| 0.5 | Evaluar eve build --release para programas repetidos o intensivos. Comparar LLVM u otras alternativas con la ruta rápida. |
| 1.0 | Mantener el intérprete de referencia y publicar únicamente perfiles y plataformas que hayan superado pruebas de equivalencia y distribución limpia. |

**Reutilización futura.** Una identidad estable localiza una función, pero su cuerpo puede haber cambiado. Validar el artefacto con el contenido ejecutable, firmas, disposición de datos, versión de semántica y del motor, objetivo, opciones y dependencias que hayan influido en el código generado. Si una función se integró dentro de otra, invalidar también esa copia. Un cambio de nombre puede conservar el código si sigue siendo equivalente y se actualizan los metadatos de diagnóstico. Ante una dependencia desconocida, reconstruir. Conservar código preparado nunca autoriza reutilizar el resultado de una llamada.

**Criterio para compilar.** Comparar para el mismo número de ejecuciones el coste inicial más el coste acumulado de correr la carga. Verificar resultados, errores, efectos y límites frente al intérprete con los mismos datos, incluidos enteros mayores que una palabra de máquina, divisiones negativas, empates y fallos. Un prototipo parcial debe rechazar las funciones no soportadas explícitamente. Solo anunciar ejecutables autónomos tras probarlos fuera del entorno de desarrollo, con sus dependencias declaradas y sin Python, eve instalado ni acceso a IA.

## 8. Lenguaje mínimo que debe aceptar el intérprete

### 8.1. Léxico y gramática

Texto UTF-8. Normalizar CRLF a LF. Cuatro espacios por nivel, sin tabuladores de sangría. Las líneas vacías y los comentarios desde `#` fuera de cadenas no alteran la indentación. Dentro de paréntesis o corchetes, los saltos son espacios. Al final del archivo cerrar la última línea y los bloques abiertos por sangría. Un fragmento transmitido a medias solo se analiza al recibir una unidad completa o una señal explícita de fin.

Identificadores sensibles a mayúsculas con patrón ASCII `[A-Za-z_][A-Za-z_0-9]*`. Los registros empiezan en mayúscula y el resto de nombres en minúscula o guion bajo. Reservar palabras de control, literales y tipos. `for` e `in` son palabras de control. `min`, `max` y `abs` no se reservan. Tras punto se admiten palabras como `return` en selectores. Cadenas de comillas dobles con escapes JSON. Enteros decimales sin signo en el léxico, con menos unario en la gramática. Identificar NL, INDENT y DEDENT antes de construir el árbol.

EBNF de referencia. Los corchetes indican una parte opcional, las llaves repetición y los símbolos entre comillas texto literal. NAME es un identificador de valor, TYPE uno de tipo. Destinos y huecos tienen espacios de nombres separados.

```ebnf
file    = { def | edit | batch } ;
def     = "fn" NAME params block
        | NAME params "=" expr NL
        | TYPE "(" field { "," field } ")" NL ;
field   = NAME ":" type ;
type    = TYPE { "[" "]" } ;
params  = "(" [ param { "," param } ] ")" ;
param   = NAME [ ":" type ] ;
block   = NL INDENT stmt { stmt } DEDENT ;
stmt    = NAME "=" expr NL | "return" expr NL | "?" NAME NL
        | "if" expr block [ "else" block ] | "while" expr block
        | "for" NAME "in" expr block ;
batch   = "begin" NL INDENT edit { edit } DEDENT "commit" NL ;
edit    = "replace" target "=" expr NL
        | "insert" NAME "." ("before" | "after") "(" NAME ")" block
        | "resolve" NAME (block | "=" expr NL)
        | "extend" TYPE field NL | "remove" TYPE "." NAME NL
        | "rename" TYPE "." NAME "->" NAME NL ;
target  = NAME "." ("return" | NAME)
          [ ".args" ( "[" INT "]" | "." NAME ) ] ;
expr    = sum [ ("==" | "!=" | "<" | "<=" | ">" | ">=") sum ] ;
sum     = product { ("+" | "-") product } ;
product = unary { ("*" | "//" | "%") unary } ;
unary   = "-" unary | primary { "." NAME [ args ] | "[" expr "]" } ;
primary = INT | STRING | "true" | "false" | NAME [ args ] | TYPE args
        | "(" expr ")" | "[" [ expr { "," expr } ] "]" | "." NAME ;
args    = "(" [ arg { "," arg } ] ")" ;
arg     = [ NAME ":" ] expr ;
```

Permitir salto de línea antes de un punto de encadenamiento si la línea continúa una expresión con sangría adicional. La forma canónica mantiene la cadena en una línea. `asc` y `desc` son marcadores de dirección únicamente en sort. El selector implícito `.campo` se liga al elemento de filter, map o sort. Rechazarlo sin ese contexto.

### 8.2. Valores, tipos y control

- Evaluar argumentos de izquierda a derecha una sola vez. Primero los posicionales, después los nombrados. Rechazar nombres desconocidos, duplicados y argumentos ausentes. Los constructores usan los campos declarados en su orden. El acceso a campos se resuelve por tipo nominal.
- Int de precisión arbitraria, Bool distinto de Int, Str Unicode, registros inmutables y listas homogéneas. El operador + acepta dos Int o dos Str del mismo tipo. Resto de aritmética para Int. División entera hacia abajo y resto asociado. Rechazar divisor cero. Igualdad estructural entre valores del mismo tipo. Orden numérico o lexicográfico para Str. Comparaciones y condiciones estrictamente tipadas.
- Cada función tiene ámbito local. La primera asignación crea un enlace. Una reasignación conserva el tipo sin modificar valores compartidos. Una variable creada en una rama se puede leer tras el if solo si queda definida en todas las rutas que continúan. Un bucle puede ejecutar cero iteraciones. No hay captura de nombres externos por las ediciones.
- `for nombre in expr` evalúa `expr` una sola vez, exige una lista homogénea y recorre sus elementos en orden. El enlace de iteración es local al bucle, no sombrea un parámetro ni un local ya definido y no queda visible después. Una lista vacía ejecuta cero vueltas. Reasignar la variable de origen dentro del bucle no altera la lista que se recorre. Las asignaciones a locales exteriores se conservan. `return` e `if` pueden aparecer en el cuerpo. Rechazar la iteración sobre un tipo que no sea lista.
- Toda función completa retorna un valor en todas las rutas que terminan. Recursión permitida. La entrada es `main()` o `main(input:T)` con un único argumento tipado proporcionado por el anfitrión (§13.2). Un módulo de funciones puede pasar check sin main. run requiere main.
- Inferir por unificación de restricciones de llamadas, operadores, campos y retornos. En v0.1 cada función tiene una firma monomorfa por programa. Resolver grupos recursivos juntos. Cuando los usos no fijen un tipo único, pedir la anotación mínima, también para listas vacías sin contexto. Prohibido asumir Any, coerciones silenciosas o elegir por orden de archivos. Un hueco puede conservar restricciones parciales. `check` infiere el programa completo. `run` infiere solo el cierre alcanzable de la entrada, de modo que un llamador independiente no contamine esa firma. No introducir polimorfismo para resolver ese conflicto.
- Listas con `.len`, índices desde cero, negativos desde el final, append, filter, map, sort, take, sum, any y all. filter requiere Bool. map proyecta una expresión por elemento. sort es estable, ascendente por defecto. take limita la cantidad a entre cero y la longitud. Acceso fuera de rango es error de ejecución. Todas conservan la entrada. `Int[].sum()` devuelve Int y `0` si la lista está vacía. `Bool[].any()` devuelve Bool y `false` si está vacía. `Bool[].all()` devuelve Bool y `true` si está vacía. Esas operaciones pueden fijar el tipo de una lista vacía cuando el contexto basta.
- `min(a, b)`, `max(a, b)` y `abs(x)` aceptan solo Int, devuelven Int, validan la aridad con rigor y no convierten Bool. Son puros, deterministas y están disponibles sin importación. Una función de usuario con el mismo nombre tiene prioridad. Un local con ese nombre no se usa como función.

### 8.3. Límites del primer lanzamiento

Sin sobrecargas, macros, paquetes, red, escritura de archivos desde eve ni imports del anfitrión. La persistencia y el transporte pertenecen a la herramienta. El intérprete recorre nodos validados. Prohibido traducir texto arbitrario a eval o exec. Exponer límites configurables de pasos y profundidad con error explícito al agotarse. Tratar un límite como fallo de ejecución, nunca como resultado parcial. Para código ajeno se requiere aislamiento externo adecuado.

### 8.4. Contrato del intérprete de referencia

**Aplicación en los hitos 2 y 3.** El primer intérprete puede recorrer el árbol resuelto directamente. Al incorporar el grafo, mantener la misma frontera. Bastan dos operaciones internas equivalentes a las siguientes. Los nombres son ilustrativos y no forman parte de la sintaxis ni de la API pública.

```text
prepare(snapshot, entry) -> executable | diagnostics
execute(executable, input, limits) -> value | runtime_error
```

1. **Fijar la entrada.** La CLI y JSON-RPC seleccionan el origen siguiendo el §13.3. Usar una revisión exacta o una instantánea de disco. Resolver una sola vez el punto de entrada y sus dependencias alcanzables. Reutilizar el análisis ya válido de esa versión. check comprueba todo el programa y nunca invoca execute.
2. **Preparar sin ejecutar.** Los cambios de edición ya se aplicaron en Core. La vista ejecutable contiene únicamente cuerpos vigentes, referencias resueltas, tipos necesarios y enlaces a rangos para diagnósticos. No recorrer el historial en cada llamada. Al abrir desde disco se sigue procesando el texto completo, incluidas sus ediciones. Una dependencia alcanzable pendiente impide ejecutar. Un hueco aislado del punto de entrada no impide run. Un error de tipos o de nombres en una función inalcanzable tampoco impide run. prepare vuelve a inferir solo el cierre alcanzable de esa revisión. No filtra un diagnóstico global después de haber unificado el programa entero. Los errores de integridad, las identidades ambiguas y las ediciones estructurales inválidas siguen bloqueando check y run. Nunca se ejecuta una revisión anterior como sustituto.
3. **Aislar cada invocación.** El anfitrión decodifica y valida la entrada antes de entrar en main. Crear un estado de ejecución nuevo con argumentos, variables locales, pila lógica de llamadas y presupuesto. Las llamadas recursivas tienen marcos independientes. Las operaciones de biblioteca comparten los tipos y reglas de evaluación de §8.2. No permitir que los valores de una invocación se filtren a otra.
4. **Preservar la instantánea.** Una edición posterior afecta a ejecuciones nuevas. Si otra revisión se confirma durante run, la ejecución iniciada conserva la versión elegida, incluidos cuerpos y referencias de diagnóstico. Evitar mantener una transacción de escritura mientras corre un programa. Se permiten nodos inmutables compartidos o una copia acotada del estado necesario.
5. **Terminar de forma explícita.** Las llamadas y vueltas de bucle deben consumir presupuesto aun cuando no produzcan salida. Comprobar la profundidad antes de entrar en otra llamada. Al fallar, devolver causa, función y posición de la instantánea ejecutada, sin resultados parciales ni excepciones Python como interfaz pública. Las cuotas del intérprete no sustituyen el aislamiento externo.
6. **Mantener una única semántica.** El motor de ejecución no analiza texto, resuelve nombres de nuevo, escribe revisiones ni accede a clientes de IA. La CLI y RPC adaptan entradas, salidas y diagnósticos del mismo núcleo. La vista puede ser una referencia de solo lectura. En v0.1 no se exige otro árbol, formato persistente, VM, JIT, compilador nativo ni sistema de plugins.

**Comprobaciones dentro de los casos existentes.** En A01 y A04 comparar la fuente con parches y la consolidada. En A11 distinguir huecos alcanzables de independientes. En A18 preparar la revisión que devuelve 10, confirmar el cambio a 24 y ejecutar ambas instantáneas por separado en ese orden. Esperar 10 y 24 sin repetir efectos. En A19 comprobar los límites con recursión y bucle. En A24 y A25 distinguir un error local independiente de un conflicto monomorfo global. En B08 alternar entradas sobre la misma vista y comprobar que el resultado de la primera no contamina la segunda.

## 9. Motor de cambios y sesiones

### 9.1. Una ruta común para todas las interfaces

`texto → tokens y rangos → árbol recuperable → símbolos y enlaces → operaciones sobre una copia → análisis → publicación atómica → vistas o ejecución`.

Los comandos de edición no son instrucciones del programa en ejecución. Registrar primero declaraciones, mantener referencias adelantadas y procesar las operaciones en orden de aparición. Un destino de edición debe estar declarado antes de la edición. Resolver referencias de cuerpos contra el estado pertinente y conservar enlaces ya establecidos al renombrar. Una definición posterior a un cambio debe usar los nombres vigentes. Validar de nuevo los usos afectados.

| Entidad mínima | Información necesaria |
|---|---|
| Símbolo | Identidad estable, nombre, ámbito, categoría, tipo, declaración y rango. |
| Nodo | Identidad, clase, hijos ordenados, origen, propietario y referencias resueltas. |
| Arista | Origen, destino, clase de dependencia y dirección inversa consultable. |
| Revisión | Identificador creciente por sesión, padre, versión del lenguaje y cambios consolidados. |
| Diagnóstico | Código estable, revisión, ubicación, causa, datos esperados y acciones disponibles. |

Conservar identidades de entidades que sobreviven a la edición. Eliminar y volver a crear una entidad con igual nombre genera una identidad nueva. Al cambiar una firma, campo o efecto, invalidar los dependientes transitivos pertinentes. La primera implementación puede recalcular para comprobar equivalencia. Antes de cerrar v0.1 debe poder reutilizar resultados de componentes independientes. Comparar periódicamente el análisis incremental con una reconstrucción limpia.

### 9.2. Precisión de los selectores

- `f.return` selecciona la expresión del único retorno de f. `f.take` selecciona la única llamada take dentro del cuerpo. Al sustituir un método, conservar su receptor y el resto de la cadena. `take(20)` en ese contexto es el nuevo tramo.
- `args[0]` selecciona el primer argumento escrito. `args.nombre` selecciona el parámetro por firma aunque se haya pasado por posición. Si falta y la firma lo permite, añadirlo por nombre. Nunca duplicarlo.
- Cero o varias coincidencias producen diagnóstico con ubicaciones y candidatos. Ofrecer un identificador transitorio de nodo a la API de edición, válido solo para esa revisión. El agente puede elegirlo sin copiar el bloque entero. El texto portable consolidado nunca depende de ese identificador.
- Se rechazan colisiones, renombrados con captura, campos todavía usados al cerrar una transacción e inserciones que no tengan ámbito válido. Una referencia textual dentro de una cadena no es un uso semántico.

### 9.3. Publicación y recuperación

Separar el borrador editable, la revisión confirmada y la instantánea del intérprete. Al abrir un archivo incompleto, conservar el borrador y sus rangos. Cada lote de patch es atómico aunque contenga varias operaciones. Si falla, conservar la revisión anterior y devolver el diagnóstico del intento. Se admiten pendientes explícitos en borrador. Una rotura sintáctica accidental no sustituye un programa válido confirmado.

Las sesiones locales se guardan en SQLite mediante transacciones. La sesión tiene identidad propia. Cuando procede de un archivo se vincula además a su ruta y versión de origen. patch cambia la sesión. Ni patch ni export sobrescriben el original. Solo el anfitrión puede publicar sobre disco tras revisar el resultado. Si el archivo cambió externamente, detener la escritura y exigir recarga o reconciliación. Leer siempre una versión de origen o revisión identificada. Exigir base en toda mutación de sesión y comprobarla de nuevo al confirmar. Un conflicto conserva los datos y devuelve la revisión actual.

En una sesión compartida, cada candidato sin confirmar y sus acciones son privados del cliente que lo prepara. No usar un único «último intento» por sesión. Las acciones se vinculan al intento y base exactos. Un fallo de otro cliente no desplaza ni publica el borrador local. Si avanza la base, conservar la propuesta, invalidar sus selectores y requerir revisión. Una lectura de revisión confirmada nunca mezcla intentos privados.

Undo crea una revisión nueva con el contenido anterior. Nunca recicla números. El exportador emite solo declaraciones vigentes en orden estable, con sangría uniforme y sin historial. Rechaza todos los huecos, tanto explícitos como accidentales, y las referencias pendientes en una exportación ejecutable. Dos exportaciones consecutivas tras recargar deben producir los mismos bytes y resultados. Se conservan fuentes originales para inspección, aunque el texto canónico pueda omitir comentarios.

## 10. Cinco capacidades obligatorias para agentes

### 10.1. Recuperar errores mediante huecos

Un hueco intencional conserva su nombre y su clase de bloque. Un fallo recuperable crea un hueco automático tipado con el rango original, fragmento, ámbito, propietario y clase esperada. No fabricar valores por defecto. Los nombres automáticos h1, h2… se asignan por posición inicial, saltando nombres ocupados. Conservarlos en la sesión mientras sobreviva el nodo. Si los límites de una construcción son inciertos, conservar la región inválida y sincronizar al siguiente bloque de nivel superior inequívoco. Nunca descartar el resto del archivo para ocultar el error.

```eve
fn calculate(a, b)
    return a +

fn main()
    return calculate(6, 4)
```

Deben quedar visibles ambas funciones. pending muestra h1, expresión esperada Int y ámbito a, b. La entrada posterior `resolve h1 = b` sustituye solo el operando ausente y permite devolver 10. Una resolución con Bool falla y conserva h1. Conservar la forma de bloque para `?formula` del §1. Un identificador inexistente, ambiguo o resuelto dos veces no modifica el estado.

Al recibir fragmentos, diferenciar «aún no ha terminado la entrada» de «falta un operando al cerrar esta unidad». El mismo texto dividido en distintas posiciones debe producir el mismo grafo al finalizar. Nunca detener al modelo en cada token.

### 10.2. Manual mínimo incorporado

`eve primer` devuelve una referencia breve de la versión instalada, legible sin conexión. `eve primer --list` enumera las secciones core, edits, collections, context y examples. `eve primer edits` devuelve solo esa parte. `--json` añade versión, identificador de contenido y secciones. Informar de tokens solo con un tokenizador identificado. Si falta, indicar null y bytes UTF-8. Invalidar la copia en caché al cambiar el contenido o la versión.

Objetivo del primer completo: 1.000 tokens, repartidos orientativamente entre sintaxis (300), funciones y tipos (200), edición (200), contexto (150) y ejemplos (150). Medir antes de recortar. El contenido debe derivar del mismo catálogo de operaciones que el intérprete. Ejecutar sus ejemplos en integración continua. No enseñar comandos de versiones futuras.

**Texto inicial para el primer** — conservar el contenido operativo al compactarlo.

> Escribe declaraciones en cualquier orden. Usa cuatro espacios. main() devuelve el resultado. Tipos Int, Bool, Str y listas T[]. Declara un registro con User(id:Int, active:Bool). Usa nombres claros y omite tipos deducibles. Una función breve se escribe double(x) = x * 2. Usa return en bloques. Recorre una lista con for value in values. Las listas admiten .len, append, filter, map, sort, take, sum, any y all. Ejemplo: users.filter(.active).map(.score).sum(). min, max y abs operan sobre Int.
>
> Si falta una decisión, escribe ?nombre como sentencia y complétala con resolve nombre seguido de un bloque. Para arreglar una expresión rota consulta pending y usa resolve h1 = expresión. Para editar una definición previa escribe replace double.return = x * 3. Agrupa ediciones dependientes con begin y commit. Los cambios ambiguos se rechazan. Lee la firma antes que el cuerpo con context --level 1. Pide level 3 para el código íntegro. Usa --since solo si conservas la vista anterior. Ejecuta check antes de publicar.

### 10.3. Diagnósticos con reparaciones aplicables

Emitir primero el problema de origen y agrupar errores derivados. La respuesta corta expone las acciones mínimas. A petición del agente, explain amplía firma, tipos, ámbito y motivo. Proponer solo ediciones cuya estructura pueda justificar el motor. Un error de tipo con varias soluciones de negocio puede carecer de propuestas.

```json
{"revision":7,"code":"E04","target":"users.filtre","actions":[{"id":"7.1","preview":"filtre → filter"}]}
```

`eve fix main.eve 7.1 --session S --base 7 --op f1` selecciona la propuesta, vuelve a comprobar revisión, destino y firma, aplica el cambio en una copia y vuelve a analizar. Cada acción se vincula a sesión, revisión y contenido del borrador o intento. Si cambió cualquiera, rechazarla. No hay corrección silenciosa, ni siquiera con un único candidato. El catálogo inicial solo necesita sugerir métodos conocidos por similitud compatible con receptor y número de argumentos. No incorporar un segundo lenguaje de parches.

### 10.4. Inferencia de efectos

El catálogo de operaciones declara sus efectos básicos. Las funciones de usuario heredan la unión de los efectos de sus llamadas, incluso en ramas condicionales. Resolver cada grupo recursivo hasta alcanzar un punto fijo. Invalidar y recalcular desde las operaciones básicas tras una eliminación para que también puedan desaparecer efectos.

| Marca interna | Significado |
|---|---|
| pure | Conjunto de efectos vacío. |
| read | Lectura externa, potencialmente variable. |
| write | Escritura persistente. |
| external | Acción externa observable. |
| unknown | Hueco, referencia sin resolver o integración sin clasificación. |

Mostrar las marcas en la firma L1 sin anotaciones obligatorias en la fuente. En v0.1 probar read, write y external con primitivas ficticias inyectadas en pruebas. No habilitar red real. unknown impide asumir pure. La pureza sola no justifica reordenar una expresión que pueda fallar o no terminar. Esta versión no autoriza caché de resultados, paralelización ni repetición automática de efectos.

### 10.5. Contexto diferencial

`eve context main.eve --session S --revision 43 --symbol ranking --level 1 --since 42` solicita la diferencia entre dos vistas equivalentes. Comparar por identidad, incluyendo altas, bajas, renombrados y cambios visibles. Distinguir entidades modificadas de dependientes afectados. Ordenar por nombre cualificado y categoría. Si solo cambia un cuerpo sin tocar la firma, marcar el símbolo como modificado sin enviar el cuerpo en L1.

```json
{"base":42,"revision":43,"level":1,"renamed":[["User.score","User.points"]],"affected":["ranking"],"more":false}
```

La clave de vista incluye sesión, versión, raíz, nivel y filtros. Para una raíz seleccionada, incluir los cambios de sus dependencias directas y las interfaces pertinentes. Si la revisión falta, pertenece a otro origen, la vista no coincide o la base está incompleta, responder `reset` y ofrecer una instantánea completa del alcance solicitado. No devolver una diferencia vacía engañosa. Mantener el número de revisión durante la paginación. Si hay límite de salida, indicar more y cursor. Evitar truncar un símbolo sin avisar. El anfitrión registra la base completa por cliente y vista después de recibir y aplicar todas las páginas. No inferir que un lector tiene la base porque otro la haya consultado o porque se envió la última página. --since declara que ese cliente conserva dicha vista. Si falta una página, repetir desde la misma instantánea o solicitar reset. No avanzar automáticamente la revisión de escritura tras una lectura, un reset o un replay. Comprobar que aplicar el delta sobre la vista conocida reconstruye la vista actual, salvo metadatos de transporte.

## 11. Contrato del entorno de programación

### CLI y API

- `eve run FILE` ejecuta la revisión solicitada una vez. Imprime el valor de main como JSON en stdout, incluidos registros como objetos. No mezclar trazas con el resultado. Si hay un borrador inválido alcanzable no ejecutar una versión anterior como sustituto.
- `eve check FILE` analiza todo el archivo sin ejecutar. `eve pending FILE` enumera huecos y referencias pendientes. `eve export FILE` escribe la fuente consolidada en stdout sin sobrescribir el archivo original.
- `eve graph FILE` expone nodos y aristas. `eve context FILE --symbol NAME --level N` lee la vista de §§3 y 10. Consultas como uses e impact son operaciones de lectura de la API. No son sentencias de ejecución.
- `eve patch FILE EDITS --base N`, `eve undo FILE --base N` y fix modifican la sesión. En los tres comandos son obligatorios --session S, --base N y --op K. Una opción ausente devuelve código 2. `eve diff FILE` muestra el cambio frente al padre. `eve explain FILE CODE` amplía un diagnóstico vigente y desambigua por ubicación.
- Salidas de proceso: 0 éxito, 1 programa inválido o ejecución fallida, 2 entrada de herramienta incorrecta, 3 conflicto de revisión. Errores humanos en stderr. Con `--json`, una única respuesta estructurada en stdout con ok, revision, result y diagnostics. Conservar Unicode. No incluir fecha, rutas absolutas locales ni valores aleatorios en salidas canónicas.
- JSON-RPC 2.0 local por stdin/stdout, un mensaje por línea, métodos `eve.open`, `eve.check`, `eve.run`, `eve.pending`, `eve.context`, `eve.graph`, `eve.patch`, `eve.diff`, `eve.undo`, `eve.export`, `eve.explain`, `eve.fix` y `eve.primer`. open acepta source o path y devuelve session y revision. Las lecturas de sesión nombran session y revision. Las ediciones patch, undo y fix llevan session, base y op. open crea una sesión nueva y no publica cambios en una ya existente. Los nombres de las opciones CLI equivalen a los campos de params sin guiones iniciales. patch acepta text o un destino de nodo emitido por el motor junto con su reemplazo. Los errores del programa son datos del resultado. Reservar errores del protocolo para mensajes o parámetros inválidos.

```json
{"jsonrpc":"2.0","id":1,"method":"eve.patch","params":{"session":"demo","base":7,"op":"p1","text":"replace calculate.return = a * b"}}
```

### Reglas para el agente que implemente eve

1. Crear primero un caso que falle, implementar la operación general y pasar una variante con nombres y valores distintos. Prohibido interceptar ejemplos, responder por coincidencia de texto o simular éxito con salidas grabadas.
2. Mantener una implementación semántica compartida por archivo, sesión, CLI y JSON-RPC. Nunca localizar símbolos con sustituciones globales de texto. La ubicación textual sirve para explicar y editar, la identidad resuelta decide el destino.
3. No exigir al LLM que escriba AST, IDs persistentes, tipos deducibles, efectos ni historial. Una acción corta y una salida compacta deben bastar cuando el destino es inequívoco.
4. check, primer, graph, context, patch y export jamás ejecutan el programa. Las pruebas de aceptación se mantienen separadas del código productivo. No relajar un caso para maquillar el resultado.
5. Cada hito entrega comandos reproducibles, pruebas ejecutadas, fallos conocidos y la próxima prueba pendiente. Si aparece una incompatibilidad conceptual, registrar el caso mínimo y preservar los trabajos independientes. No ampliar la gramática para resolver un único ejemplo. Un error en una función que main no alcanza no debe impedir ejecutar main.
6. No afirmar ahorros comparando caracteres con tokens ni extrapolar desde un programa. Registrar modelo, tokenizador, versión del lenguaje, coste del primer, caché y reintentos. Un lote sin aciertos se informa como tal, sin dividir por cero.

## 12. Criterios de aceptación y cierre

Cada caso y sus extensiones del §14.3 son obligatorios para cerrar v0.1. El primer hito funcional abarca los pasos 1–3 del §5 y solo exige A01–A03. A01–A19 y A21–A28 se ejecutan sin proveedor de IA, red ni credenciales. A20 requiere un informe, que puede declarar pendiente la evaluación externa. El hito 4.5 exige A21–A28 y no adelanta el hito 5.

| ID | Prueba | Resultado exigido |
|---|---|---|
| A01 | Programa del §1 antes y después de replace | 10 y 24. |
| A02 | Cambiar calculate por combine y argumentos por 7 y 3 | 10 y 21. |
| A03 | Ejecutar la versión consolidada sin base local | 24. |
| A04 | Guardar, exportar, recargar en otra carpeta y volver a exportar | Mismos bytes, mismo resultado, sin historial. |
| A05 | Ranking del §4 con homónimos, puntuaciones empatadas y 21 activos | Orden estable, límite 20 y homónimo intacto. |
| A06 | Conflicto al renombrar a un campo existente | Revisión y grafo previos intactos. |
| A07 | Insertar en normalize y cambiar el límite a 1 | Queda la fila de 9. Dos llamadas take exigen desambiguar. |
| A08 | Fibonacci para −1, 0, 1, 2 y 10 | Coincide con §4.2. |
| A09 | Mismo programa enviado completo y partido en cada límite de token | Grafo observable y diagnósticos finales equivalentes. |
| A10 | Resolver h1 del §10 con Bool y luego con b | Rechazo reversible y después 10. main permanece visible. |
| A11 | Hueco en función independiente de main | run de main funciona, check global falla. |
| A12 | Dos escritores parten de la misma revisión | Solo uno confirma. El otro recibe conflicto y puede refrescar su vista. |
| A13 | Corregir filtre y reutilizar después la acción | Primera corrección válida. La acción caducada nunca modifica otro nodo. |
| A14 | Grupo recursivo con llamada ficticia write, después retirada | Efecto propagado y después eliminado. Ninguna llamada durante análisis. |
| A15 | Renombrar, borrar y recrear símbolos, paginar y pedir delta | Se distinguen identidades. Vista reconstruida idéntica a la completa. Base perdida genera reset. |
| A16 | Ejecutar los ejemplos del primer y consultar una sección ausente | Ejemplos válidos y diagnóstico con secciones disponibles. |
| A17 | Deshacer tras reiniciar sesión y editar externamente el archivo | Undo crea nueva revisión. Escritura obsoleta bloqueada. |
| A18 | Comparar CLI, JSON-RPC, reconstrucción completa y análisis incremental | Mismo resultado semántico. Sin repetir efectos. |
| A19 | Evaluar lista vacía sin tipo, índice inválido, división por cero y bucle infinito | Error concreto de tipo, rango, división o presupuesto. No inventar resultados. |
| A20 | Comparar una tarea de creación, otra de edición y otra de navegación | Informe con costes completos y limitaciones. Si no hay acceso a modelos, marcar la comparación pendiente. |
| A21 | Recorrer una lista con for, incluidos vacíos, anidados y return interno | Orden estable, cero vueltas si está vacía y el enlace no sale del bucle. |
| A22 | min, max y abs con Int, Bool y aridad incorrecta | Resultados enteros. Bool y aridad inválida se rechazan. |
| A23 | sum, any y all, también tras filter y map, y sobre listas vacías | 0, false y true en vacío. Encadenar users.filter(.active).map(.score).sum(). |
| A24 | Función independiente con error de tipos | run de main funciona. check global falla. |
| A25 | Llamador independiente que usa una función monomorfa con otro tipo | check detecta el conflicto. run de main devuelve el resultado de su cierre. |
| A26 | Hueco dentro de for, resuelto después | El hueco se puede completar. main permanece visible. |
| A27 | replace de un destino único dentro de for | Cambia solo esa llamada. Dos coincidencias se rechazan. |
| A28 | Reasignar la lista de origen dentro de for | El recorrido conserva la lista evaluada al entrar. |

### Prueba inicial lista para copiar

Guardar este bloque en `tests/test_forward.py`. Ejecutar `python -m unittest discover -s tests -p test_forward.py -v` con la CLI local instalada. Las pruebas comprueban A01–A03 y no requieren que exista todavía export. Inicialmente deben fallar si falta la implementación. No marcan como completado ningún caso por sí solas.

```python
import json
import subprocess
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

def run_eve(tmp_path: Path, source: str):
    path = tmp_path / "main.eve"
    path.write_text(source, encoding="utf-8")
    result = subprocess.run(
        ["eve", "run", str(path)], cwd=tmp_path,
        text=True, capture_output=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)

def program(name, a, b, replace):
    text = (
        f"fn main()\n    return {name}({a}, {b})\n\n"
        f"fn {name}(a, b)\n    ?formula\n\n"
        "resolve formula\n    return a + b\n"
    )
    if replace:
        text += f"\nreplace {name}.return = a * b\n"
    return text

class Forward(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_a01_add(self):
        self.assertEqual(run_eve(self.root, program("calculate", 6, 4, False)), 10)

    def test_a01_replace(self):
        self.assertEqual(run_eve(self.root, program("calculate", 6, 4, True)), 24)

    def test_a02_add(self):
        self.assertEqual(run_eve(self.root, program("combine", 7, 3, False)), 10)

    def test_a02_replace(self):
        self.assertEqual(run_eve(self.root, program("combine", 7, 3, True)), 21)

    def test_a03_clean(self):
        source = "fn main()\n    return calculate(6, 4)\n\nfn calculate(a, b)\n    return a * b\n"
        self.assertEqual(run_eve(self.root, source), 24)
```

**Condición de entrega.** Separar «núcleo implementado», «conformidad comprobada» y «ventaja medida». Informar por ID de todo lo pendiente. Las metas porcentuales del §6 son hipótesis. No cambiar el lenguaje ni las pruebas para garantizar que se alcancen.

## 13. Integración con agentes y programas externos

**Revisión 3 · 22 de diciembre de 2026.** Este apartado fija las fronteras entre editor, motor, archivo y orquestador. No añade palabras reservadas. Los casos de uso son pruebas de diseño, no compromisos de construir un producto por fila.

### 13.1. Escenarios que guían el diseño

| Uso | Ejemplo de trabajo | Qué debe garantizar eve | Cuándo |
|---|---|---|---|
| Cursor, edición en línea | Completar una función mientras otra está rota | Recuperación local, rangos y diagnósticos estables | 0.1 |
| Cursor, tareas paralelas | Dos alternativas para ranking | Copias independientes y exportaciones revisables | 0.1 |
| Codex, tarea larga | Continuar una migración tras perder contexto | Recuperar fuente, revisión y pendientes. El plan vive en el repositorio | 0.1 |
| Claude Code, segundo agente | Analizar impacto sin publicar cambios | Lectura ligada a una revisión exacta | 0.1 |
| Copilot y revisión de PR | Comparar el archivo que recibirá el revisor | check sobre disco en una copia limpia | 0.1 |
| Agente local pequeño | Corregir un error con contexto corto | Primer por sección, diagnóstico breve y fix acotado | 0.1 |
| Agente sin terminal | Enviar una función en memoria | open por source y JSON-RPC sin archivos auxiliares | 0.1 |
| CI sin conexión | Comprobar cada cambio antes de integrarlo | Códigos de salida estables y JSON sin textos extra | 0.1 |
| Simulaciones de Intent | Puntuar y ordenar recorridos ya calculados | Entradas tipadas, orden estable, salida JSON | 0.1 |
| Evaluación de modelos | Comparar respuestas con etiquetas conocidas | Función pura, mismos datos y misma versión | 0.1 |
| Procesado de logs | Filtrar miles de eventos antes de mandarlos al modelo | Retornar solo registros relevantes | 0.1 |
| Calidad de datos | Detectar precios negativos o registros incompletos | Separar filas inválidas de un fallo de ejecución | 0.1 |
| Reglas de producto | Determinar acceso según plan y uso | Entradas explícitas, sin reloj oculto | 0.1 |
| Políticas de CI | Clasificar cambios que requieren revisión | El programa decide con datos suministrados. El anfitrión aplica la política | 0.1 |
| Exploración de algoritmos | Comparar tres funciones sobre los mismos casos | Entradas idénticas, presupuestos y pruebas externas | 0.1 manual, 0.3 automatizado |
| Automatización de catálogos | Filtrar un JSON ya descargado | Inyectar datos ahora. Añadir paginación con fallos controlados después | 0.1–0.2 |
| Integración con hojas de cálculo | Transformar filas sin exponer el fichero al modelo | Adaptador externo de CSV a entradas tipadas | 0.2 |
| Agente MCP | Pedir una firma o aplicar un parche | Adaptador sobre la API ya probada, sin otro motor semántico | 0.2 |
| IDE y revisión humana | Mantener comentarios y formato al editar una línea | Conservar el original ahora. Edición textual localizada antes de integración nativa | 0.2 |
| Monorepo | Cambiar una interfaz usada por varios archivos | Identidad por módulo, dependencias cruzadas y confirmación de conjunto | Antes de admitir varios módulos |
| Servicio de ejecución remota | Ejecutar una regla propuesta por un usuario externo | Aislamiento real, límites de recursos y permisos del anfitrión | Antes de aceptar código externo |
| Automatización repetida | Especializar una transformación que hoy ejecuta un LLM | Ejemplos reservados y ruta de recuperación | 0.5 |

### 13.2. Una entrada útil sin construir un sistema de E/S

**Hito 6, después de las colecciones.** Mantener main() y añadir una única forma alternativa, main con un argumento anotado. La herramienta convierte un valor JSON en valores eve antes de llamar a la función. Las operaciones del programa siguen siendo puras. No hay un tipo dinámico JSON ni acceso directo a la red.

```eve
Journey(id:Int, friction:Int, abandoned:Bool)

fn main(rows:Journey[])
    return rows.filter(.abandoned).sort(.friction, desc).take(2).map(.id)
```

```sh
printf '%s\n' '[{"id":1,"friction":9,"abandoned":false},{"id":2,"friction":5,"abandoned":true},{"id":3,"friction":8,"abandoned":true}]' | eve run journeys.eve --input -
```

Resultado esperado: `[3,2]`. Sin entrada, main() conserva su comportamiento. Con `--input -`, la CLI lee un único documento JSON por stdin. En JSON-RPC, enviar el valor en params.input de eve.run, nunca leer stdin dentro de esa llamada. Rechazar entrada ausente o sobrante, campos desconocidos, ausentes o repetidos, tipos incorrectos, null y números que no sean enteros. Indicar la ruta del dato problemático, por ejemplo `input[1].friction`, sin volcar datos del cliente. Detectar claves repetidas en cada objeto durante la decodificación inicial, antes de construir diccionarios, también dentro de params.input. Un adaptador que ya recibió un mapa normalizado no puede certificar la ausencia de duplicados en el documento original. Validar los bytes en el primer punto de entrada disponible. No redondear enteros al transportarlos por un cliente de precisión limitada. Si el cliente no puede representarlos exactamente, debe informar del límite en lugar de entregar un valor alterado. El anfitrión proyecta las columnas necesarias. No incorporar los valores de entrada a la sesión, primer, diff o historial de código. Los límites de proceso y la protección de datos corresponden al anfitrión.

### 13.3. El archivo que se prueba debe ser el que se entrega

- Por defecto, run y check de CLI leen exactamente los bytes del archivo pasado. Sin base SQLite, sin búsqueda de borradores y sin edición implícita. La opción explícita `--session S --revision N` lee una instantánea del motor. También se aplica a graph, pending, context y export. Sin sesión esas operaciones usan el archivo, sin historial. diff y --since requieren sesión. Para diff sin revisión explícita fijar la cabecera al iniciar la lectura. Si se facilitan ruta y sesión deben corresponder al mismo origen. Una revisión solicitada ausente nunca se sustituye por la actual. Las vistas devuelven reset y las demás lecturas un error. Las respuestas con --json, los diagnósticos y JSON-RPC identifican origen y versión. Para lecturas directas de disco, revision es null y la versión de origen identifica los bytes leídos. run sin --json imprime únicamente el valor JSON del programa. export sin --json imprime únicamente el texto consolidado. No confundir ejecución de disco con ejecución de sesión.
- CLI `eve open FILE --json` equivale a eve.open y devuelve sesión, revisión inicial, versión de origen y pendientes. El anfitrión conserva la pareja sesión/revisión por agente. Una apertura nueva crea una sesión independiente. Compartir sesión exige pasar su identificador de forma explícita. Si se abre source en memoria no existe ruta que vigilar.
- `eve export FILE --session S --revision N` produce texto portable en stdout. Capturarlo en memoria o en un archivo temporal distinto del original. Nunca redirigir la salida sobre la entrada. El anfitrión compara con el original, revisa el diff y aplica el cambio en su propia copia aislada. El exportador canónico puede omitir comentarios. No automatizar una reescritura destructiva de archivos humanos. Antes de entregar, ejecutar check y las pruebas sobre la fuente materializada en un entorno limpio.
- Mantener SQLite, recibos y cursores fuera de Git y separados por espacio de trabajo. No usar solo el nombre de rama, la ruta relativa o el directorio Git compartido como clave. Identificar la copia por su raíz física y la ruta normalizada del archivo. Comparar contenido de origen, no solo fecha o tamaño. Si cambia, preservar el borrador y señalar `SOURCE_CHANGED`. La recuperación a otro destino queda disponible sin sobrescribir el original. Una comprobación de disco no bloquea a un editor externo. La garantía atómica del §14 termina en la base de la sesión.
- Las consultas para editores exponen rangos con inicio incluido y fin excluido, desplazamientos en bytes UTF-8 de la fuente identificada, desde cero. Conservar mapa al original tras normalizar saltos de línea. El adaptador convierte a las posiciones de su editor. Si una ubicación procede de un parche, identificar el fragmento. No aplicar un rango de otra revisión.
- El anfitrión puede guardar un relevo mínimo con referencia de Git o fuente exportada, versión de eve, alcance, objetivo, pruebas ejecutadas y pendientes. Un identificador local de sesión no es portable. Tras perder contexto, pedir una vista completa acotada y reanudar los deltas únicamente con una base conocida.

## 14. Varios agentes sin sobrescrituras silenciosas

### 14.1. Dos modalidades, un solo motor

**Trabajo largo o alternativas.** Usar una copia de trabajo aislada por agente. El coordinador asigna responsabilidades y reúne los cambios con Git. Un solo integrador revisa el resultado y ejecuta de nuevo las pruebas sobre el conjunto. Dos ramas pueden compilar por separado y contradecirse, por ejemplo si una cambia de euros a céntimos y la otra conserva un umbral en euros. Aportar una prueba compartida de unidades. No deducir compatibilidad funcional de la ausencia de conflicto textual.

**Edición corta en una misma sesión local.** Muchos lectores pueden consultar una instantánea. Todos preparan sus cambios fuera de la transacción de escritura. Cada confirmación exige la revisión en la que se basó el trabajo. Solo una puede avanzar la misma base, incluso si las funciones son distintas. Este coste es deliberado en v0.1. Usar copias aisladas para tareas realmente independientes. No bloquear una función durante la generación del modelo.

### 14.2. Contrato mínimo de publicación

1. Toda mutación de sesión lleva session, base y op. op es una clave opaca elegida por el anfitrión para una intención, estable entre reintentos. El identificador de transporte JSON-RPC no la sustituye. Faltan datos: error de herramienta antes de tocar el estado. Las ediciones escritas dentro de un archivo siguen sin metadatos de coordinación.
2. Comprobar sesión y consultar recibo por (session, op) y cabecera en una misma instantánea de lectura, mediante una consulta o una transacción explícita corta. Cerrar la lectura antes de preparar el candidato. Dos consultas independientes podrían observar estados distintos y devolver un falso conflicto a quien ya confirmó su cambio. La misma solicitud ya confirmada devuelve su resultado original con replay=true, aunque haya avanzado la sesión. Devolver también head actual por separado. Una misma clave con distinta base, método, destino o contenido da `OP_MISMATCH`. Comparar una representación estable del método y parámetros semánticos, sin incluir el identificador de transporte. La clave queda reservada al confirmar.
3. Si no hay recibo y la base difiere, devolver `STALE_BASE`. No intentar interpretar el parche contra otra versión. Preparar e inspeccionar el candidato solo sobre la instantánea indicada. Comprobar el origen en sesiones de archivo. Ninguna inferencia remota ni llamada a un modelo dentro de la transacción.
4. En una transacción SQLite breve de escritura (BEGIN IMMEDIATE), verificar de nuevo sesión y recibo antes de decidir un conflicto. Si apareció un recibo, aplicar exactamente el paso 2, sin otra escritura. En otro caso comprobar base y versión de origen registrada, insertar la nueva revisión y avanzar la cabecera con condición sobre sesión y base. Exigir exactamente una fila actualizada. Guardar revisión, cambios, índices persistentes necesarios y recibo en la misma transacción. Si algo falla, revertir todo. Responder únicamente después de confirmar. SQLite ocupado tras una espera acotada genera `BUSY` recuperable, nunca éxito ni conflicto ficticio.
5. Conservar recibos durante la vida de la sesión. Si se descarta la sesión, devolver `SESSION_GONE`, sin recrearla bajo el mismo identificador. Un timeout de transporte permite repetir exactamente la petición con la misma op. Una nueva intención tras revisar un conflicto necesita otra op. Esta garantía cubre las ediciones confirmadas dentro de la sesión. No garantiza una sola ejecución de run, llamadas externas ni publicaciones en Git. No reintentar efectos externos automáticamente.
6. Undo es una nueva mutación sobre la cabecera indicada. Solo revierte la última revisión, cuyo resumen debe consultar el agente. No permite deshacer selectivamente una revisión anterior pasando por encima de otra. Un agente que quiera revertir solo su trabajo propone un parche compensatorio contra la revisión vigente.

Ejemplo con dos agentes que leyeron la revisión 7. El primero publica la 8. El segundo recibe una respuesta como la siguiente.

```json
{"ok":false,"revision":8,"result":{"base":7,"changed":["ranking"],"more":false},"diagnostics":[{"code":"STALE_BASE","retryable":false}]}
```

La cabecera observada (head) y la revisión de un resultado anterior (revision) pueden diferir. El sobre --json o result de JSON-RPC lleva los metadatos de repetición. Ejemplo de reintento exitoso después de otra edición:

```json
{"ok":true,"revision":8,"head":9,"replay":true,"result":{"changed":["ranking"]},"diagnostics":[]}
```

El anfitrión conserva la revisión 8 como resultado de esa operación. No presume conocer la 9. BUSY permite espera limitada y repetición idéntica con la misma op. STALE_BASE, OP_MISMATCH, SOURCE_CHANGED y SESSION_GONE requieren intervención del anfitrión. Usar código CLI 3 para conflicto o contención de estado y distinguirlos por el código de diagnóstico. Reservar código 2 para solicitudes mal formadas.

El segundo conserva su propuesta, consulta el delta o una vista nueva, comprueba los supuestos afectados y decide si rehace el cambio. Nunca limitarse a sustituir 7 por 8. Si ambos editaban take, presentar el conflicto al coordinador. Si la base de lectura se perdió, usar reset. El conflicto de edición y el reinicio de una vista son eventos distintos.

### 14.3. Pruebas adicionales dentro del alcance existente

| Caso | Extiende | Resultado exigido |
|---|---|---|
| B01 | A12 | Ocho escritores distintos sobre la misma base producen una confirmación y siete conflictos tras resolver BUSY. |
| B02 | A12 | Ocho entregas de la misma mutación producen una revisión y siete recibos repetidos. Otra carga con esa op falla. Intercalar un commit entre la primera lectura y la confirmación de un duplicado. Exigir replay, nunca un falso STALE_BASE. Repetir tras otra edición y comprobar revision frente a head. |
| B03 | A12 y A17 | Fallo antes del commit deja cabecera e historial intactos. Pérdida de respuesta tras commit permite recuperar el resultado sin duplicar la edición. Forzar BUSY, liberar el escritor y repetir con la misma op. |
| B04 | A17 | Undo conserva monotonicidad. Una operación basada en una revisión antigua sigue caducada aunque vuelva el mismo texto. |
| B05 | A04 y A18 | Dos worktrees con la misma ruta relativa y dos sesiones del mismo archivo no comparten borradores. La CLI de disco y la CI limpia ven la misma fuente. |
| B06 | A15 | Cada lector conserva su propia base. Un cursor de otra vista, revisión o sesión no puede saltarse cambios. Perder una página en un lector y comprobar que el otro no lo marca completo. Dos intentos fallidos no comparten acciones de reparación. |
| B07 | A07 y A18 | Rangos correctos con emoji, acentos y CRLF. Un cambio externo de igual tamaño bloquea la publicación. |
| B08 | A18 | El caso journeys devuelve [3,2] en CLI y RPC. Entrada incorrecta falla antes de ejecutar. Una segunda ejecución no hereda datos de la primera. Probar claves repetidas dentro de un objeto anidado por ambos transportes y verificar que run sin --json conserva la salida cruda. |
| B09 | A20 | Dos cambios compatibles para Git pero incompatibles en unidades fallan en una prueba conjunta. Registrar el caso aunque aún no haya modelos disponibles. |

Hitos 1–4 y 4.5 intactos. B01–B05 corresponden al hito 5 y su integración CLI al 6. B06–B08 corresponden al 6. B09 al 7. Comparar más adelante trabajo completado por unidad de tiempo, tokens de coordinación por tarea, conflictos por confirmación, intentos repetidos y regresiones tras integración frente a un agente.

**Ensayo aislado del protocolo.** En diez rondas de SQLite local con ocho procesos por carrera se reprodujeron B01 y B02 para una cabecera y recibos, ocho avances independientes por ronda, rollback simulado y rechazo de base antigua tras avanzar de nuevo. El ensayo no implementa el motor, no prueba fallos físicos, colisiones de Git ni tiempos de modelos. Repetir B01–B09 contra eve antes de declarar conformidad.

**Revisión técnica posterior.** Se repitieron las diez rondas del ensayo original. En una prueba local independiente con dos conexiones SQLite se reprodujo el falso conflicto al leer recibo y cabecera por separado. Con una misma instantánea y la segunda consulta del recibo al publicar se recuperó la confirmación previa. También se comprobó la contención temporal y el riesgo de perder claves JSON duplicadas al decodificar directamente a un mapa. Estas observaciones justifican las reglas de §§13–14. El script original ensaya el núcleo transaccional y no reproduce por sí solo todos estos casos adicionales.

### 14.4. Qué posponer y qué dato justificaría adelantarlo

- **0.2.** Adaptador MCP si un cliente requiere herramientas en lugar de shell o JSON-RPC. Añadir integración de editor y conservación de comentarios antes de editar automáticamente fuentes humanas. Incorporar el adaptador HTTP del §4.3 tras medir casos con datos locales.
- **0.3.** Si los conflictos entre cambios independientes dominan el tiempo de integración, probar revalidación selectiva por entidades leídas, escritas y dependencias. Dos escrituras sobre símbolos distintos no bastan para declarar independencia. Recalcular selectores, firmas, efectos y pruebas conjuntas. Ante incertidumbre, conservar el rechazo de v0.1.
- **Solo con necesidad demostrada.** Módulos antes de operaciones interarchivo. Coordinador remoto únicamente si varios hosts deben compartir una sesión viva. Hasta entonces dejar al anfitrión el reparto de tareas, ramas, permisos, aislamiento de servicios y presupuestos. No introducir CRDT, bloqueos de larga duración, roles de agente ni fusiones autónomas en el lenguaje.

### Referencias de diseño

Los comportamientos anteriores son decisiones de eve. Estas fuentes documentan los escenarios y técnicas de referencia.

- [Cursor · agentes paralelos y copias de trabajo](https://cursor.com/blog/agent-best-practices) y [experimentos de coordinación y bloqueos](https://cursor.com/blog/scaling-agents).
- [OpenAI · tareas largas con Codex](https://developers.openai.com/blog/run-long-horizon-tasks-with-codex) y [Claude Code · sesiones de agentes](https://code.claude.com/docs/en/agent-view).
- [Anthropic · continuidad entre sesiones](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents) y [procesamiento de datos antes de entrar al contexto](https://www.anthropic.com/research/code-execution-with-mcp).
- [Git · worktree](https://git-scm.com/docs/git-worktree) y [GitHub · revisión de aportaciones de Copilot](https://docs.github.com/en/copilot/how-tos/copilot-on-github/use-copilot-agents/review-copilot-output).
- [SQLite · aislamiento](https://www.sqlite.org/isolation.html) y [AWS · operaciones repetibles tras un fallo de transporte](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/).
- [Open Policy Agent · decisiones en CI](https://www.openpolicyagent.org/docs/cicd) y [dbt · comprobaciones de datos](https://docs.getdbt.com/reference/data-test-configs).
- [SQLite · transacciones de lectura y escritura](https://www.sqlite.org/lang_transaction.html) y [RFC 8259 · objetos y números JSON](https://www.rfc-editor.org/rfc/rfc8259).
