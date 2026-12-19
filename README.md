# Proyecto Pokémon — Wiki en SQLite

Una "wiki" personal de Pokémon (pokémon, movimientos, habilidades y tipos) construida
descargando datos de [PokeAPI](https://pokeapi.co/) y guardándolos en una base de
datos SQLite local (`pokedex.db`), con una pequeña interfaz de consola para explorarla.

## Estructura

```
.
├── requirements.txt
├── pokedex.db              # generado por populate.py
├── cache/                  # respuestas JSON/HTML crudas de las fuentes (generado)
├── scripts/
│   ├── update_all.py       # orquesta TODO el refresco de datos, en orden, con chequeo de salud
│   ├── prune_roster.py     # recorta `pokemon` al roster real de Champions
│   └── prune_items.py      # recorta `items` a los relevantes en combate
└── src/
    ├── api_client.py       # cliente HTTP con caché en disco (toggleable por llamada)
    ├── db.py                 # esquema y conexión SQLite
    ├── roster.py             # reglas compartidas: roster de referencia + resolver nombre→id
    ├── champions_roster_seed.json  # complemento a mano (la legalidad sale de Showdown: champions_pokemon)
    ├── populate.py           # ETL: PokeAPI → tipos, habilidades, movimientos, especies, pokémon
    ├── populate_items.py     # ETL: PokeAPI → objetos
    ├── populate_vgc.py       # ETL: pkmn/smogon → estadísticas de uso "championsvgc2026"
    ├── populate_smogon.py    # ETL: smogon.com/stats → uso mensual por regulación (M-A..M-D, bo1/bo3)
    ├── stats.py              # consultas de solo lectura sobre smogon_* (top, ficha, tendencia, velocidades)
    ├── populate_champions.py # ETL: metavgc.com → equipos de torneo reales
    ├── populate_replicas.py  # ETL: victoryroad.pro → equipos con código de réplica
    ├── populate_regulations.py # ETL: victoryroad.pro → resumen de cada regulación
    ├── damage_calc.py        # fórmula de daño Gen 9 usada por la calculadora web
    ├── cli.py                 # wiki por línea de comandos
    ├── web.py                 # wiki con interfaz web (Flask)
    ├── templates/              # plantillas HTML (Jinja2)
    └── static/style.css       # estilos de la interfaz web
```

## Instalación

```bash
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
```

## Poblar la base de datos

Descarga toda la Pokédex (pokémon, movimientos, habilidades, tipos y especies) desde
PokeAPI. La primera vez tarda varios minutos; las respuestas se cachean en `cache/`,
así que si se interrumpe se puede volver a ejecutar y no se repiten descargas ya hechas.

```bash
python -m src.populate
```

Para hacer una prueba rápida con pocos elementos por categoría:

```bash
python -m src.populate --limit 20
```

## Fuentes de datos y cómo actualizarlas

Toda la información competitiva (sets, equipos, objetos) viene de webs
externas que cambian con el tiempo: aparecen torneos nuevos, una regulación
añade pokémon, un sitio rediseña su HTML... Para que "actualizar con lo
último" sea un comando y no una excavación arqueológica, **todo el refresco
se hace con un único script**:

```bash
python scripts/update_all.py
```

Esto ejecuta, en orden, los ETL de abajo y termina con `prune_roster.py` +
`prune_items.py` (recortan `pokemon`/`items` a lo relevante para Champions) y
una comprobación de salud que avisa si algo huele mal (p. ej. una fuente que
de repente devuelve 0 resultados — la señal de que cambió de estructura y el
scraper dejó de encontrar nada, sin dar ningún error). Para no repetir la
descarga completa de PokeAPI (~1350 pokémon) si solo interesa refrescar sets:

```bash
python scripts/update_all.py --skip-full-pokemon
```

### Lista de fuentes

| Fuente | Qué aporta | Script | Fragilidad conocida |
|---|---|---|---|
| [PokeAPI](https://pokeapi.co/) | Pokémon, movimientos, habilidades, tipos, especies | `populate.py` | Formas recién añadidas a veces no traen sprite todavía (hay fallback a home/official-artwork, ver `populate.py`) |
| PokeAPI | Objetos | `populate_items.py` | El catálogo supera los 2000 objetos; si vuelve a crecer, subir el `limit` de la URL |
| [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) (código de GitHub fijado a un commit, mod de Champions) | Movimientos al día con Champions: poder, precisión, PP, tipo, prioridad, descripciones, y *flags* de mecánica (contacto, sonido, puño, mordisco, pulso, corte...) en `moves.flags`, efectos secundarios en `moves.secondaries` (Sheer Force), `pokemon.nfe` (Eviolite), habilidades de formas que PokeAPI aún no tiene, **movimientos aprendibles de Champions** (sustituyen a los de PokeAPI) y textos de habilidades; los cambios frente a Gen 9 quedan en `move_changes` (se muestran en `/move/<n>`, `/history` y `/pokemon/<n>`); los cambios entre regulaciones (mod anterior vs actual: campos de movimientos, objetos legales, learnsets) quedan en `regulation_changes` (sección "Cambios entre regulaciones" de `/history`) | `populate_showdown.py` + `tools/showdown/export_moves.js` | Necesita **Node + npm**. No usa el paquete npm (va por detrás de las regulaciones): la primera vez descarga el tarball de GitHub en `SHOWDOWN_SHA` (`src/populate_showdown.py`) y lo compila fuera del proyecto, en `%LOCALAPPDATA%/pokemon-champions-wiki/showdown/<sha>` (OneDrive bloquea `node_modules`; `npm ci` + `node build`; override `SHOWDOWN_DIR`). **Actualizar Showdown:** cambiar `SHOWDOWN_SHA` por un commit reciente de master y re-ejecutar el pipeline (se recompila solo); el log imprime el SHA y la versión. El mod vigente se deduce de `config/formats.ts`: formato `[Gen 9 Champions] VGC 2026 Reg M-<letra>` más alto (hoy M-D -> `champions`); la regulación anterior es el formato más reciente con otro mod (hoy M-B -> `championsregmb`; M-C comparte mod con M-D). El overlay corre justo tras `populate.py`, también con `--skip-full-pokemon` |
| [pkmn/smogon](https://github.com/pkmn/smogon) (dataset `data/sets/championsvgc2026.json`) | Estadísticas de uso reales (sets, no equipos) | `populate_vgc.py` | El nombre del archivo cambia cada temporada (`championsvgc2027`,...) — si el refresco deja de encontrar sets nuevos, comprobar si pkmn/smogon publicó un archivo con otro nombre y actualizar `FORMAT` |
| [smogon.com/stats](https://www.smogon.com/stats/) (carpetas mensuales, `chaos/<formato>-<cutoff>.json`, formatos `gen9championsvgc2026reg<m?>[bo3]`) | Uso mensual real del ladder por regulación (M-A a M-D) y modo (bo1/bo3): % de uso y ranking (cutoffs 1760 y 0) y, del mes con más batallas de cada formato (cutoff 1760), habilidades, objetos, repartos (ya en Puntos de Esfuerzo), movimientos, compañeros y teras. Tablas `smogon_formats/usage/details`; consultas en `src/stats.py` | `populate_smogon.py` | Los índices de meses/archivos se piden sin caché (crecen cada mes); los JSON de cada mes sí se cachean. Si el health check dice "0 formatos", cambió el listado o el patrón de nombres de formato (`FORMAT_RE`; una regulación nueva `regme` ya casa con `m[a-z]`). Nombres que no casan → `SLUG_REMAPS` en `roster.py`. Corre **antes** de `prune_roster` (que conserva lo que tiene uso aquí) |
| [metavgc.com](https://metavgc.com/) | Equipos de torneo reales con set completo (objeto/habilidad/EVs/movimientos) | `populate_champions.py` | Ya cambió una vez su esquema de URLs de equipo (quitó el sufijo `-place-1st`) rompiendo el scraper en silencio (0 equipos, sin error). Las colecciones destacadas (`COLLECTIONS`) rotan con el tiempo — si bajan los equipos encontrados, visitar la home y actualizar la lista de slugs |
| [victoryroad.pro](https://victoryroad.pro/champions-replica/) | Equipos con **código de réplica** para importar directamente en el juego, archivados por regulación | `populate_replicas.py` | `PAGES` tiene `/champions-replica/` (regulación vigente), `-m-a/` y `-m-b/` (archivo); cuando la vigente termine, victoryroad archivará una nueva (`-m-c/`, `-m-d/`...) — añadirla a `PAGES` para no perder esos equipos como pasó una vez con M-A. La página `-m-a/` muestra el código como una imagen (no extraíble sin OCR) y sin paste — esos equipos se guardan igualmente con `team_code=NULL` (plantilla y resultado sí se conservan; ver `team["code"] or None` en `_parse_page`) |
| [victoryroad.pro](https://victoryroad.pro/champions-regulations/) | Resumen de cada regulación: fechas, Pokémon/Megas/objetos añadidos, torneos que la usaron | `populate_regulations.py` | Las listas de Pokémon añadidos son capturas de pantalla (no extraíbles); solo se guarda el **conteo**. Las Megas y objetos nuevos sí salen como texto, pero los objetos vienen pegados sin separador — se reconstruyen comparando contra `items.display_name` (longest-match), así que esta fuente debe correr **después** de `populate_items.py`. No documenta nerfs/cambios de equilibrio — fuente pendiente de encontrar |

Fuentes investigadas y descartadas (no hacía falta integrarlas, ver sesión
de diseño): Bulbagarden (bloqueado por protección anti-bot), Pikalytics y
ChampDex (no dan equipos con código propio, solo estadísticas o un buscador
de códigos ajenos), Pokémon Zone y Limitless (sin revisar a fondo).

### Por qué `pokemon` e `items` necesitan "poda" después de cada refresco

`populate.py` y `populate_items.py` descargan el catálogo **completo** de
PokeAPI (~1350 pokémon, ~2200 objetos de todos los juegos), no solo lo que
existe en Pokémon Champions — no hay ninguna API fiable que diga "esto es
Champions-legal" (se probó con pokebase.app y con el catálogo de
metavgc.com; ambos acabaron bloqueados o sin paginación accesible). Por eso:

- `scripts/prune_roster.py` conserva un pokémon si es **legal en Champions
  según Pokémon Showdown** (tabla `champions_pokemon`, que rellena
  `populate_showdown.py` con el mod de la regulación vigente: cuando una
  regulación nueva añade especies, aparecen solas), si tiene algún set/equipo
  real guardado o uso en Smogon, o si está en `src/champions_roster_seed.json`
  (complemento a mano, solo para algo legal que Showdown no marcara).
- `scripts/prune_items.py` sigue el mismo principio pero sin lista a mano:
  conserva un objeto si aparece en algún set real o si su categoría de
  PokeAPI es relevante en combate (`BATTLE_CATEGORIES` en ese script).

Ambas podas, y el cómo convertir "Charizard Mega Y" o "basculegion-male" al
id correcto de `pokedex.db`, viven centralizadas en `src/roster.py` — si una
fuente nueva nombra un pokémon de forma rara, el remap se añade ahí UNA vez
y lo heredan las tres fuentes de sets.

## Usar la wiki

### Menú interactivo (recomendado)

La forma más sencilla de usar la wiki es el menú interactivo: elige una opción
y escribe el nombre que buscas, sin recordar comandos ni flags.

```bash
python -m src.cli menu
# o simplemente, sin argumentos:
python -m src.cli
```

En Windows también puedes hacer doble clic en `pokedex.bat` (en la raíz del
proyecto) para abrir el menú directamente.

### Comandos directos

```bash
# Ficha completa de un pokémon (tipos, stats, habilidades, movimientos, evoluciones)
python -m src.cli pokemon pikachu

# Detalles de un movimiento
python -m src.cli move thunderbolt

# Detalles de una habilidad y qué pokémon la tienen
python -m src.cli ability levitate

# Tabla de efectividad de un tipo (fortalezas/debilidades)
python -m src.cli type dragon

# Buscar pokémon por filtros combinables
python -m src.cli search --type fire --min-speed 90
python -m src.cli search --legendary --generation generation-i
```

## Interfaz web

Una versión con botones, filtros y enlaces entre páginas (pokémon, movimientos,
habilidades y tipos), pensada para navegar con el ratón en el navegador.

```bash
python -m src.web
```

Abre http://127.0.0.1:5000 en tu navegador. Incluye:

- Buscador (arriba a la derecha) por pokémon, movimiento, habilidad o tipo.
- Ficha de pokémon con sprite, tipos, stats con barras coloreadas, habilidades,
  evolución y la tabla completa de movimientos aprendibles (con tipo, método,
  potencia/precisión/PP/prioridad y descripción), filtrable por nombre.
- Sets competitivos de VGC (si el pokémon tiene alguno): objeto, habilidad,
  naturaleza, reparto de EVs/IVs, tipo de Teracristal y movimientos recomendados,
  todos enlazados a sus páginas correspondientes.
- "Equipos" (`/equipos`, enlace en la barra superior): lista de los equipos de
  Pokémon Champions recopilados de metavgc.com, cada uno con sus 6 pokémon.
  Cada equipo tiene una página de detalle con el set completo de cada
  miembro y enlaces a la página original en metavgc.com y a su paste de
  Pokémon Showdown. Desde la ficha de un pokémon, cada set de Champions
  enlaza al equipo (o equipos) de torneo donde se usó.
- Páginas de movimiento (con lista alfabética y filtrable de pokémon que lo
  aprenden), habilidad y tipo, todas enlazadas entre sí.
- Búsqueda avanzada (`/search`) con los mismos filtros que `cli search`, pero
  con un formulario.
- "Calculadora" (`/calculadora`, enlace en la barra superior): calculadora de
  daño de Pokémon Champions inspirada en
  [NCP-VGC-Damage-Calculator](https://github.com/nerd-of-now/NCP-VGC-Damage-Calculator).
  Dados un pokémon atacante y uno defensor (nivel, reparto completo de
  EVs/IVs en las 6 estadísticas, naturaleza y cambios de estadística) y un
  movimiento (golpe crítico, movimiento en combate doble, atacante quemado,
  clima), calcula con la fórmula de la generación 9 (`src/damage_calc.py`)
  las estadísticas resultantes, el multiplicador STAB, la efectividad de
  tipo, el rango de daño (con la tirada aleatoria 85-100%), el porcentaje de
  los PS del defensor y los golpes necesarios para KO. No tiene en cuenta
  objetos, habilidades, terrenos ni Teracristalización (no existe en Pokémon
  Champions); las Mega Evoluciones son pokémon con sus propias estadísticas y
  tipos (escribe su nombre, p. ej. `charizard-mega-y`).

  Al escribir el nombre de un pokémon, un desplegable "Set competitivo" se
  rellena con sus sets guardados en `competitive_sets` (agrupados por
  popularidad para Pokémon Champions, igual que en su ficha), y al elegir uno
  se cargan automáticamente su naturaleza y reparto de EVs/IVs; para el
  atacante, además, aparece un selector con sus 4 movimientos para comparar
  el daño de cada uno con un clic. El campo de cada pokémon sugiere (con
  autocompletado) los nombres de los pokémon que tienen al menos un set
  competitivo guardado.
- Botón de "Pokémon aleatorio".

Para detener el servidor, pulsa `Ctrl+C` en la terminal donde se ejecuta.

## Iniciar sesión / contraseña

La web es de lectura pública. Para editar (Mis equipos, notas, cálculos
guardados, sets manuales en `/sets-input`) hay que iniciar sesión en `/login`;
Mis equipos, `/sets-input`, `/database` y los cálculos guardados solo se ven
con sesión iniciada. Todos los POST exigen login y token CSRF.

1. `python scripts/set_password.py` pide la contraseña dos veces y crea
   `instance/auth.json` (hash + clave de sesión; está en `.gitignore`).
2. `python scripts/deploy.py` sube ese archivo al servidor solo si allí no hay
   uno (nunca imprime su contenido): la contraseña se puede cambiar desde la
   web (🔑, `/cuenta/contrasena`) y el despliegue no debe pisarla. Para imponer
   la local tras `set_password.py`: `python scripts/deploy.py --push-auth`.
   Alternativa: variables de entorno `APP_PASSWORD_HASH` / `APP_SECRET_KEY`,
   que tienen prioridad sobre el archivo (entonces no se cambia desde la web).
3. Sin configuración nadie puede entrar (la web queda de solo lectura).
   Tras 5 fallos seguidos desde una IP (la real del visitante, `X-Real-IP` del
   proxy de PythonAnywhere), el login se bloquea 5 minutos. Cambiar la
   contraseña cierra las demás sesiones abiertas.

Tus datos (equipos, notas, cálculos, sets manuales) viven en `user.db`, aparte
de `pokedex.db`, que se sobrescribe en cada despliegue. `deploy.py` no sube
`user.db` (salvo la primera vez, si el servidor no tiene uno) y antes de cada
despliegue guarda una copia del del servidor en `backups/`.
`python scripts/deploy.py --pull-user-db` trae el `user.db` del servidor a
local (con backup previo). Ruta alternativa: variable `USER_DB_PATH`.

## Esquema de la base de datos

- `types`, `type_effectiveness` — los 18 tipos y su tabla de efectividad
- `abilities` — habilidades con su efecto (en inglés)
- `moves` — movimientos: tipo, poder, precisión, pp, categoría, efecto
- `items` — objetos (recortado a los relevantes en combate por `prune_items.py`)
- `pokemon_species` — datos a nivel especie: generación, descripción Pokédex,
  legendario/mítico, evoluciones
- `pokemon` — formas individuales: estadísticas base, sprite, altura, peso
  (recortado al roster de Champions por `prune_roster.py`)
- `pokemon_types`, `pokemon_abilities`, `pokemon_moves` — relaciones N:M
- `competitive_sets` — sets competitivos por pokémon (objeto, habilidad,
  naturaleza, EVs/IVs, Teracristal y movimientos), con tres formatos:
  `champions` (equipos reales de metavgc.com, `populate_champions.py`),
  `championsvgc2026` (estadísticas de uso de pkmn/smogon, `populate_vgc.py`)
  y `replica` (equipos de Victory Road sin detalle de set,
  `populate_replicas.py`); más `user` para los sets guardados a mano desde la
  calculadora
- `teams` — equipos de torneo completos (título, URL de origen, enlace al
  paste, `team_code` —código de réplica para importar en el juego, solo en
  equipos de Victory Road—, y `placement`/`tournament` como columnas propias
  —**no** derivar el puesto con una regexp sobre `title`: el título mete la
  fecha en medio y algo como "November 1st" rompe cualquier búsqueda de "1st"
  de puesto—), poblada por `populate_champions.py` y `populate_replicas.py`;
  cada fila de `competitive_sets` con `team_id` referencia su equipo de
  origen. La página `/history` (Meta History) usa `placement IN ('1st',
  'Champion')` para listar ganadores de torneo
- `regulations` — resumen de cada regulación (fechas, Pokémon añadidos,
  Megas y objetos nuevos como listas JSON, torneos), poblada por
  `populate_regulations.py`; se muestra en `/history` junto a los ganadores

## Idiomas

La interfaz está traducida a inglés y español, pero **el español está desactivado** en la web publicada:
solo está activo el inglés y no se muestra el selector. Para reactivarlo, variable de entorno
`APP_LANGUAGES=en,es` (en PythonAnywhere: pestaña *Web* → *Environment variables*, o en el WSGI) y
recargar; con 2+ idiomas activos vuelve el selector **EN | ES** (ruta `GET /lang/<en|es>?next=...`).
Idioma (entre los activos): cookie `lang` (1 año) > cabecera `Accept-Language` > inglés. El inglés es el idioma fuente:
todo texto visible va en `_("English text")` (plantillas y `.py`) y su traducción en
`src/translations/es.json` (clave = texto inglés; marcadores `%(nombre)s`). Plurales con `ngettext`.
`python scripts/check_translations.py` lista claves que faltan / sobran (debe dar 0 FALTAN).

Nombres de datos del juego (Pokémon, movimientos, habilidades, objetos, tipos, naturalezas) en español:
columnas `name_es` / `display_name_es` rellenadas desde PokeAPI (`names[]`, idioma `es`) por
`populate.py` / `populate_items.py`; las formas (Megas, regionales) salen del `names` de `pokemon-form`
o, si falta, de la especie + sufijo. En plantillas: `pname()`, `mname()`, `aname()`, `tname()`, `iname()`,
`nname()` (con respaldo inglés). Las URL y slugs siguen en inglés; buscadores y calculadora aceptan ambos.
En español, movimientos y habilidades muestran la descripción de PokeAPI (`flavor_es`) y debajo la
descripción inglesa de Showdown (refleja los cambios de Champions).

## Tests

```
pip install -r requirements-dev.txt
pytest
```

Usan la `pokedex.db` real (si falta, se saltan con un aviso). Cubren:

- `tests/test_damage_calc.py` — 58 casos de la calculadora comparados con
  `@smogon/calc` (resultados precalculados en `tests/fixtures/calc_cases.json`,
  campo `expected: [min, max]`; no hace falta Node para correrlos) y los
  helpers de `damage_calc`. Un caso con campo `known_difference` se salta y
  documenta dónde Champions se aparta legítimamente de Gen 9.
- `tests/test_routes.py` — las páginas públicas devuelven 200 y las entradas
  falsas nunca dan 500.
- `tests/test_data_integrity.py` — invariantes de los datos (sin pokémon sin
  tipos/habilidades/movimientos, sets con `pokemon_id` válido, tabla de
  tipos, `move_changes` no vacía...).

**Regenerar las expectativas del oráculo** (solo si cambias a propósito el
comportamiento de la calculadora o añades casos; requiere Node):
`python tests/oracle/regen_expected.py`. Un test rojo no se arregla
regenerando: significa que la calculadora se ha desviado de Showdown.

## Actualización automática

Todo el refresco es automático: la tarea de Windows `PokemonChampionsWikiUpdate`
lanza **cada día a las 07:00** (o en cuanto se encienda el PC) `scripts/scheduled_update.py`, que:

1. Copia `pokedex.db` (si algo falla, la restaura: nunca queda a medias).
2. Una vez por semana prueba el **último Pokémon Showdown** (master de GitHub);
   si con él todo pasa, queda fijado en `instance/showdown_sha.txt`. Si no, lo
   descarta, repite con el anterior y lo avisa.
3. `update_all.py` completo → exige "Todo OK" → `pytest`.
4. Despliega **solo lo que cambió**: la BD si cambió su contenido (huella sin la
   fecha de `meta`), el código si hay commits nuevos. Sin cambios, no toca nada.
5. Comprueba que la web publicada responde (detecta también la caducidad del plan gratuito).
6. Guarda el estado en `instance/update_status.json` y lo sube: quien inicia sesión
   ve un aviso arriba si algo falló o si lleva más de 3 días sin una actualización
   buena, y el detalle (cambios, Showdown, log) en `/database`.

Las fuentes se descubren solas (meses de Smogon, colecciones de metavgc, páginas de
réplicas de Victory Road, regulación vigente de Showdown, especies y objetos legales),
así que una regulación nueva no requiere tocar código. Logs en
`logs/update-AAAAmmdd-HHMM.log` (los 30 últimos). Opciones: `--no-deploy`,
`--quick` (`--skip-full-pokemon`), `--no-showdown-check`.

Instalar / quitar la tarea (solo con la sesión de Windows iniciada; necesita Node y `.pa_api_token`):

```
powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1
powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -At 06:30 -RunNow
powershell -ExecutionPolicy Bypass -File scripts\install_scheduled_task.ps1 -Uninstall
```

Lo único que no se puede automatizar: el **plan gratuito de PythonAnywhere** desactiva
la web si no se pulsa *Run until 3 months from today* (pestaña *Web*) cada 3 meses, y
su API no ofrece forma de renovarla. Si se cae, el paso 5 lo detecta y salta el aviso.

`deploy.py` sube el último commit de código y `pokedex.db`; cambios de
código sin commitear no se despliegan.

## Próximos pasos posibles

- Encontrar una fuente para nerfs/cambios de equilibrio por regulación
  (`populate_regulations.py` solo documenta qué se añadió).

- Generar páginas Markdown estáticas a partir de la base de datos.
- Añadir cadenas de evolución completas (`/evolution-chain`).
