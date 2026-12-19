# CLAUDE.md

Contexto para trabajar en este proyecto entre sesiones. Para instalación,
features de la web y la lista completa de fuentes de datos, ver `README.md`
— este archivo es solo lo que no es obvio leyendo el código.

## Qué es esto

Wiki + herramienta de referencia competitiva para "Pokémon Champions" (Flask
+ SQLite, `pokedex.db`). Repo en GitHub (`DRabanedo/pokemon-champions-wiki`,
público). En local: `python -m src.web`, puerto 5000.

## Publicar en PythonAnywhere

La web publicada es https://DRabanedo.pythonanywhere.com. Se despliega
**solo** con `python scripts/deploy.py` desde este PC: sube por API el código
cambiado desde el último despliegue (contenido del último commit), sube
`pokedex.db` y recarga la web. En PythonAnywhere **no** se usa `git pull` ni
`update_all.py` (el plan gratuito bloquea las webs de origen). `pokedex.db`
no está en git a propósito (~13 MB generados). El token de la API va en
`.pa_api_token` o `PA_API_TOKEN`, nunca en el repo.

**Antes de desplegar, correr `pytest`.** Si cambias a propósito la calculadora,
refresca las expectativas con `python tests/oracle/regen_expected.py` (ver
README § Tests).

## Actualización automática (decisión del usuario: TODO automático)

La tarea de Windows `PokemonChampionsWikiUpdate` (`scripts/install_scheduled_task.ps1`)
lanza **a diario** `scripts/scheduled_update.py`: copia `pokedex.db` → `update_all.py`
completo → "Todo OK" → `pytest` → despliega **solo si cambió** (datos: huella
`db.data_fingerprint`; código: commits nuevos) → comprueba la web publicada →
escribe y sube `instance/update_status.json` (aviso arriba para quien inicia sesión
y tarjeta en `/database`). Si algo falla, restaura la copia y no publica nada.
Al añadir una fuente o un paso nuevo, **no debe requerir intervención manual**:
nada de listas a mano que haya que ampliar, descubrir páginas/meses/regulaciones
desde la propia fuente, y si cambia de estructura que la comprobación de salud
lo detecte (para que el aviso salte). Única excepción conocida: el plan gratuito
de PythonAnywhere caduca a los 3 meses y su API no permite renovarlo (botón
"Run until 3 months from today" en la pestaña Web); la comprobación de la web
publicada avisa si se cae.

## Cómo actualizar los datos

**Un solo comando:** `python scripts/update_all.py` (o con
`--skip-full-pokemon` para no repetir la descarga completa de PokeAPI).
Termina con una comprobación de salud — si dice "0 sets" para algún formato,
una fuente cambió de estructura y el scraper dejó de encontrar nada *sin dar
ningún error*; hay que ir a revisar esa web a mano. Ver README §
"Fuentes de datos" para la lista completa con fragilidades conocidas de
cada una.

## Reglas que NO hay que romper otra vez

Estas son cosas que ya se rompieron una vez esta sesión por no seguir la
regla — anotadas aquí para no repetir el error:

- **`pokemon` e `items` son subconjuntos curados, no el catálogo completo de
  PokeAPI.** `populate.py`/`populate_items.py` traen TODO (~1350 pokémon,
  ~2200 objetos); `scripts/prune_roster.py`/`prune_items.py` recortan a lo
  relevante en Champions justo después. Si falta un pokémon/objeto que
  debería existir, **no lo insertes a mano** — o bien ya tiene datos reales y
  basta con re-correr el pipeline completo, o bien es legal pero sin uso
  todavía: `prune_roster.py` conserva sola las especies legales según
  Showdown (`champions_pokemon`, mod vigente); `src/champions_roster_seed.json`
  queda solo como complemento si Showdown no la marcara. Para
  objetos, `prune_items.py` conserva los legales en Champions según
  Showdown (`champions_items`), los que tienen uso real y los de categorías
  de combate de PokeAPI (`BATTLE_CATEGORIES`). Ojo: Showdown marca como no
  legales objetos que sí aparecen en sets de torneo (Assault Vest, Choice
  Band/Specs) — por eso la lista de Showdown solo **añade**, nunca poda.
- **Precedencia de datos de movimientos: Showdown (mod Champions) > PokeAPI.**
  `populate_showdown.py` es un overlay que corre justo después de `populate`
  (y también con `--skip-full-pokemon`): sobrescribe poder, precisión, PP,
  prioridad, tipo, clase, objetivo y textos (`effect`/`short_effect`) con los
  de Showdown, porque PokeAPI no refleja los cambios de Champions; el texto
  de PokeAPI solo queda si Showdown no tiene descripción. Las listas de
  mecánicas de la calculadora (contacto, sonido, puño...) ya no existen:
  salen de `moves.flags`. No parchear `moves` a mano ni reintroducir listas
  en `web.py`; los cambios Champions vs Gen 9 viven en `move_changes`.
  Showdown también manda en los **movimientos aprendibles** (`pokemon_moves`
  se reemplaza con la lista de Champions, `learn_method='champions'`; solo
  se conserva PokeAPI si Showdown no tiene lista para ese Pokémon) y en los
  **textos de habilidades**. Además aporta `moves.secondaries` (Sheer Force),
  `pokemon.nfe` (Eviolite) y rellena habilidades **solo** de formas que
  PokeAPI deja sin ninguna (Megas nuevas de Champions). Nombres de Pokémon
  que no casan con el id de Showdown → `SPECIES_ID_REMAPS` en
  `populate_showdown.py`.
- **Showdown viene de GitHub, no de npm.** El commit sale de env `SHOWDOWN_SHA` >
  `instance/showdown_sha.txt` > `DEFAULT_SHOWDOWN_SHA` (`populate_showdown.current_sha`);
  se descarga/compila solo en `%LOCALAPPDATA%/pokemon-champions-wiki/showdown/<sha>`
  (fuera de OneDrive a propósito: OneDrive bloquea `node_modules` y npm falla con EPERM).
  **Se actualiza solo:** `scheduled_update.py` prueba el master más reciente una vez
  por semana y lo fija en `instance/showdown_sha.txt` solo si pasan la comprobación
  de salud y los tests (si no, vuelve al anterior y lo avisa). El mod vigente
  sale del formato `[Gen 9 Champions] VGC 2026 Reg M-?` más alto de
  `formats.ts` (hoy M-D = `champions`; M-B = `championsregmb`). Las diferencias
  entre regulaciones van a `regulation_changes` (se muestra en `/history`).
- **Nunca un whitelist hardcodeado en `web.py` que duplique una tabla.**
  Pasó dos veces (`COMPETITIVE_POKEMON`, `CHAMPIONS_ITEMS`): alguien filtró
  resultados de búsqueda contra un `frozenset` escrito a mano en vez de
  consultar la tabla directamente, y se quedó desactualizado en silencio
  (los Regis y media base de objetos desaparecieron de los buscadores sin
  que nada fallara). Si hace falta filtrar qué pokémon/objeto es válido, el
  filtro va en la tabla (vía las podas) o en `src/roster.py`, nunca en medio
  de una función de `web.py`.
- **Caché: las páginas "índice" se piden con `use_cache=False`, las de
  detalle NO.** `src/api_client.py` cachea en disco por URL sin expiración.
  Para listados que crecen con el tiempo (colecciones de metavgc.com, el
  JSON de pkmn/smogon, el catálogo de objetos de PokeAPI) hay que forzar
  `use_cache=False` o el "refresco" nunca vería nada nuevo. Las páginas de
  detalle (un equipo publicado, un recurso de PokeAPI) sí se cachean,
  porque una vez publicadas no cambian — cachearlas también ahorra miles de
  peticiones. Si una página de PokeAPI recién añadida aparece sin sprite,
  puede ser caché vieja de cuando esa forma todavía no tenía sprite
  publicado: borrar su `cache/pokemon_<id>.json` y re-pedir.
- **Resolución de nombre→pokémon centralizada en `src/roster.py`.** Las tres
  fuentes de sets (vgc, champions, replicas) necesitan convertir un nombre
  de la fuente externa al id de `pokedex.db`; esa lógica (y los remaps raros
  tipo "basculegion-male" → "basculegion") vive en un solo sitio. Si una
  fuente nueva nombra algo raro, el remap se añade en `SLUG_REMAPS` ahí, no
  en el script de esa fuente.
- **Uso de Smogon (`populate_smogon.py`, paso 7 de `update_all`).** Va
  antes de `prune_roster` a propósito: resuelve nombres contra `pokemon` sin
  podar y la poda conserva lo que sale en `smogon_usage`. Con
  `--skip-full-pokemon` la tabla ya está podada y los pokémon podados salen
  como "sin coincidencia" (esperado). Detalle (objetos, repartos...) solo del
  mes con más batallas por formato, cutoff 1760; el uso va de todos los meses.
  Repartos ya en Puntos de Esfuerzo (1 PE = 8 EV, `PE_TO_EV`). Consultas solo
  vía `src/stats.py`, no SQL suelto en `web.py`.
- **`scripts/update_all.py` imprime en orden "lógico" aunque los
  sub-scripts (`prune_roster.py`, `prune_items.py`) corran como subproceso**
  — ya tiene `line_buffering=True` puesto para evitar que el log salga
  desordenado; si se reescribe el orquestador, mantenerlo.
- **No asumas que una página "sin resultados" está vacía de verdad.**
  victoryroad.pro/champions-replica-m-a/ parecía no tener equipos
  aprovechables porque el código viene como imagen — pero la plantilla y el
  resultado del torneo sí eran extraíbles, y se recuperaron 122 equipos
  históricos guardándolos con `team_code=NULL`. Antes de descartar una
  fuente por "no tiene lo que busco", mirar qué SÍ tiene.

## Login y datos del usuario (`user.db`)

- Auth en `src/auth.py`: una contraseña de admin (hash en `instance/auth.json`,
  gitignored, o env `APP_PASSWORD_HASH`/`APP_SECRET_KEY`); `scripts/set_password.py`
  la fija. Lectura pública, salvo `/mis-equipos*`, `/sets-input`, `/database` y
  cálculos guardados (requieren login). TODO POST exige login + CSRF
  (`before_request` en `auth.init_app`, red de seguridad además de `@login_required`).
  Un formulario/fetch POST nuevo necesita `csrf_token` oculto / cabecera `X-CSRFToken`.
- **Las tablas del usuario (`my_teams`, `my_team_members`, `global_notes`,
  `lead_decisions`, `saved_calculations`, `user_sets`) viven en `user.db`
  (`src/user_db.py`), NUNCA en `pokedex.db`.** Ni `db.SCHEMA`, ni los populate,
  ni `update_all.py` pueden crearlas: una copia vacía en `main` taparía el
  `user.db` adjuntado (ATTACH `userdata`). Los sets de `/sets-input` van a
  `user_sets`, no a `competitive_sets`. `user_db.ensure()` migra datos legados.
- `deploy.py` nunca sube `user.db` (salvo si el servidor no tiene), hace backup
  en `backups/` antes de cada despliegue y sube `instance/auth.json` **solo si el
  servidor no tiene** (se cambia desde la web en `/cuenta/contrasena`; `--push-auth`
  fuerza la local). `--pull-user-db` trae el del servidor.
- La sesión guarda una huella del hash (`pwv`): cambiar la contraseña invalida
  las demás sesiones. El límite de intentos usa `auth.client_ip()` (X-Real-IP
  solo si el peer es privado/loopback); no uses `request.remote_addr` directo.

- **El español está APAGADO en la web (decisión del usuario, dic. 2026)** —
  solo se quitó el botón: `i18n.ENABLED` = `("en",)` salvo env
  `APP_LANGUAGES=en,es` (con 2+ idiomas vuelve el selector). La traducción
  se sigue manteniendo igual (regla de abajo) para poder reactivarla; los
  tests la prueban con el español activado (`tests/conftest.py`).
- **Idiomas (en/es): todo texto nuevo de la interfaz pasa por `_("English")`
  y se añade a `src/translations/es.json`** (plantillas, flash/errores/etiquetas
  en `.py`; constantes de módulo con `N_()` y se traducen al mostrarlas).
  Correr `python scripts/check_translations.py` (0 FALTAN) y `pytest`. Los
  nombres en español de Pokémon/movimientos/habilidades/objetos/tipos/
  naturalezas vienen de PokeAPI vía pipeline (`name_es`), **nunca a mano**.
  Las URL/slugs siguen en inglés. Al mostrar nombres usar `pname()`/`mname()`/
  `aname()`/`tname()`/`iname()`/`nname()`, no `slug|replace('-', ' ')`.

## Fecha del proyecto

Este proyecto vive en una línea temporal ficticia ambientada en 2026
(Pokémon Champions, Worlds 2026, regulaciones M-A a M-D...). Las webs reales
que se scrapean (metavgc.com, victoryroad.pro, pkmn/smogon) reflejan ese
contenido ficticio — no asumas que algo "no puede ser verdad" por no encajar
con el 2025 real; confía en lo que la web en vivo diga.
