# 🎵 Music Lab

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.14+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-0.136+-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/JavaScript-ES6+-F7DF1E?style=for-the-badge&logo=javascript&logoColor=black" alt="JavaScript" />
  <img src="https://img.shields.io/badge/PyTorch-2.12+-EE4C2C?style=for-the-badge&logo=pytorch&logoColor=white" alt="PyTorch" />
  <img src="https://img.shields.io/badge/Whisper-AI-412991?style=for-the-badge&logo=openai&logoColor=white" alt="Whisper" />
  <img src="https://img.shields.io/badge/uv-Package_Manager-DE5FE9?style=for-the-badge&logo=astral&logoColor=white" alt="uv" />
</p>

<p align="center">
  <strong>Tu biblioteca de música en local, con letra sincronizada por IA, karaoke, recortes y videos listos para publicar.</strong>
</p>

---

## 🌟 Descripción General

**Music Lab** es una aplicación web que corre en tu propio equipo. Descarga una canción, consigue su letra, la sincroniza palabra a palabra, separa la voz de la instrumental y exporta videos con la letra animada para TikTok, Reels, Shorts o YouTube.

Lo que puedes hacer con ella:

| | |
| :--- | :--- |
| 🎧 **Escuchar** | Reproductor con luces que siguen la música, letra en vivo, karaoke y cola de reproducción. |
| 📝 **Letras** | Búsqueda automática, editor y exportación con tiempos (LRC, SRT, VTT). |
| 🎤 **Sincronizar** | Whisper y Demucs calculan cuándo suena cada palabra. |
| ✂️ **Recortar** | Fragmentos que heredan la letra, el karaoke y la portada de la canción. |
| 🎬 **Crear videos** | Formatos Reproductor, Terminal y Color, con vista previa fiel. |
| 🔍 **Descubrir** | Tu recap, tus playlists y tus favoritas de Spotify, listas para descargar. |
| 🗂️ **Administrar** | Espacio en disco, limpieza por partes y papelera con restauración. |

<p align="center">
  <img src="docs/screenshots/player_karaoke.webp" alt="Reproductor de Music Lab con la letra en vivo y la biblioteca" width="95%" />
</p>

---

## 📸 Vistas de la Aplicación

| Letras | Recortar |
| :---: | :---: |
| <img src="docs/screenshots/lyrics_editor.webp" alt="Editor de letras con exportación LRC, SRT y VTT" width="100%" /> | <img src="docs/screenshots/trim_clips.webp" alt="Recorte sobre la forma de onda y lista de recortes" width="100%" /> |
| **Editor, limpieza del texto y exportación con tiempos** | **Selección sobre la forma de onda y tus recortes** |

| Sincronización | Video: formato Reproductor |
| :---: | :---: |
| <img src="docs/screenshots/video_studio_sync.webp" alt="Sincronización con Whisper y Demucs" width="100%" /> | <img src="docs/screenshots/video_studio_clip.webp" alt="Formato Reproductor con vista previa" width="100%" /> |
| **Whisper, aislamiento de voz y detección de silencios** | **El mismo reproductor de la web, en video** |

| Video: formato Color | Video: formato Terminal |
| :---: | :---: |
| <img src="docs/screenshots/video_studio_color.webp" alt="Formato Color con paletas y contraste" width="100%" /> | <img src="docs/screenshots/video_studio_styles.webp" alt="Formato Terminal con sus temas" width="100%" /> |
| **Paletas sugeridas o tus propios colores** | **Estilo editor de código con cuatro temas** |

| Videos generados | Administrar biblioteca |
| :---: | :---: |
| <img src="docs/screenshots/video_library.webp" alt="Galería de videos generados" width="100%" /> | <img src="docs/screenshots/library_manage.webp" alt="Espacio en disco y limpieza de la biblioteca" width="100%" /> |
| **Galería con filtros, búsqueda y vista previa** | **Qué ocupa cada canción y qué puedes borrar** |

<sub>Capturas de la aplicación en uso con una biblioteca real. Parte de la letra se muestra difuminada a propósito; las canciones, letras y portadas pertenecen a sus autores.</sub>

---

## 🚀 Características Principales

### 🎧 1. Reproductor

* **Luces que siguen la música:** el fondo toma los colores de la portada y se mueve con los graves, medios y agudos de lo que suena. Respeta la opción del sistema de reducir el movimiento.
* **Letra en vivo:** se rellena palabra a palabra, y pulsar un verso salta a ese punto de la canción. Avisa con una cuenta de entrada antes de que vuelva la voz tras un instrumental.
* **Pantalla completa y tamaño ajustable** para leer la letra desde lejos.
* **Modo karaoke:** cambia la canción por su instrumental sin voz.
* **Biblioteca a tu manera:** favoritas, filtros (con karaoke, sin letra), búsqueda y orden por título, artista, fecha o duración. «Siguiente» respeta el filtro y el orden elegidos.
* **Cola «a continuación»**, aleatorio sin repeticiones y repetición de una canción o de toda la lista.
* **Velocidad y temporizador:** de 0.5× a 2× sin cambiar el tono, y apagado a los 15, 30 o 60 minutos o al acabar la canción.
* **Soundcheck:** mide el volumen de cada canción (EBU R128) y lo acerca a −14 LUFS al reproducir, sin saturar ni modificar el archivo.
* **Ficha y portada:** edita título y artista, busca la portada en Deezer e iTunes o sube una propia.
* **Sesión persistente:** al volver, retoma la última canción en el segundo exacto, con tu volumen y tus modos.
* **Mini reproductor** en el resto de secciones, y control desde las teclas multimedia, los auriculares o el sistema.

### 📝 2. Letras

* **Letra automática al descargar,** desde el catálogo abierto [LRCLIB](https://lrclib.net). También puedes buscarla cuando quieras o escribirla a mano.
* **Preparar el texto:** quita de un clic notas como `[Coro]` y los espacios sobrantes, que confunden al karaoke.
* **Corregir sin perder el karaoke:** si solo arreglas erratas o saltos de línea, se conservan los tiempos ya calculados.
* **Exportar con tiempos:** LRC, LRC por palabra, SRT y VTT, para otros reproductores o editores de video.
* **Canciones y recortes por separado,** cada uno con su propia letra.

### 🎤 3. Sincronización con IA

* **Tiempos por palabra** con Whisper Timestamped, alineados con la letra que tú guardaste. Puedes elegir idioma y modelo (`tiny`, `base`, `small` o `medium`, el recomendado).
* **Voz aislada con Demucs,** para que la batería o los instrumentales no despisten a Whisper. La voz y la instrumental se guardan en FLAC y se reutilizan.
* **Control con el catálogo:** si LRCLIB trae tiempos por verso, sirven para detectar y recolocar versos que Whisper situó tarde.
* **Calidad medida:** cada sincronización se califica como alta, buena, a revisar o baja. Solo las dos primeras se usan en karaoke y video.
* **GPU de Apple Silicon** si está disponible, y CPU en cualquier otro caso. El modelo se libera de la memoria tras cinco minutos sin uso.

### ✂️ 4. Recortes

* **Selección sobre la forma de onda** con tiradores, tiempos exactos, duraciones rápidas de 15, 30 y 60 s y teclas para marcar mientras suena.
* **Fundidos opcionales y escucha en bucle** antes de guardar. La canción original nunca se modifica.
* **Heredan lo que ya tenías:** los versos del tramo, la portada y, si la canción estaba sincronizada, también el karaoke.
* **De recorte a video en un clic,** y otro para enviar a la papelera los que ya exportaste.

### 🎬 5. Generador de Videos

| Formato | Tamaño | Cómo se ve |
| :--- | :--- | :--- |
| **Reproductor** | 1920×1080, 60 fps | El reproductor de la web: luces con los colores de la portada que se mueven con la música, tarjetas de cristal y letra que se desplaza y se rellena palabra a palabra. |
| **Terminal** | 1080×1920, 30 fps | Un editor de código: líneas numeradas, línea activa, cursor y barra de estado. Cuatro temas: Terminal Signal, Medianoche Neon, Atardecer Pulse y Nube Frost. |
| **Color** | 1080×1920, 30 fps | Póster tipográfico con ocho paletas sugeridas o tus propios colores, y aviso de contraste. |

* **Vista previa fiel:** los tres formatos se previsualizan con cuadros del mismo renderizador que exporta el video.
* **Elige el fragmento por estrofas** o por segundos.
* **Dos distribuciones de letra:** en bloques o un solo verso por pantalla.
* **Tipografía, tamaño y escritura progresiva** (las palabras aparecen a medida que se cantan) en Terminal y Color.
* **Tiempos de la canción original:** el video de un recorte muestra el reloj y el progreso del tema completo.
* **Galería de videos:** búsqueda, filtros por formato, vista previa al pasar el cursor y acciones para descargar, mostrar en carpeta, renombrar o eliminar.

### 🔍 6. Descubrir y Descargar

* **Tu Spotify:** los cinco artistas y las cinco canciones del mes, tus playlists y tus favoritas.
* **Al Lab con un clic:** busca el audio de cada canción y la añade a tu biblioteca con su letra y su portada.
* **Desde un enlace:** pega una URL de YouTube, SoundCloud u otro sitio compatible con yt-dlp y se guarda en MP3.

> Descarga solo contenido del que tengas derechos o una licencia adecuada.

### 🗂️ 7. Administrar

* **Qué ocupa cada canción:** audio, letra, sincronización, voz, instrumental y videos.
* **Limpieza por partes, por canción o en lote.** Por ejemplo, puedes borrar solo las pistas separadas, que se regeneran cuando hagan falta.
* **Papelera:** todo lo que eliminas se puede deshacer o restaurar hasta que la vacíes.
* **Archivos sin canción** detectados y **estado del sistema** con las herramientas instaladas y el espacio libre.

### ⚡ 8. En Toda la App

* **Paleta de comandos (`⌘K` / `Ctrl+K`):** encuentra canciones sin importar las tildes, cambia de sección o ejecuta acciones.
* **Tareas siempre a la vista:** descargas, sincronizaciones y videos muestran su progreso en cualquier sección, sobreviven a una recarga y se pueden cancelar. Las pesadas van de una en una para no agotar la memoria.
* **Protección local:** la app rechaza cambios enviados desde otras páginas abiertas en tu navegador.

---

## ⌨️ Atajos de Teclado

| Tecla | Acción | Tecla | Acción |
| :--- | :--- | :--- | :--- |
| `Espacio` | Reproducir o pausar | `⌘K` / `Ctrl+K` | Buscar canciones y acciones |
| `←` `→` | Saltar 5 segundos | `/` | Buscar en la biblioteca |
| `⇧←` `⇧→` | Cambiar de canción | `⌘S` / `Ctrl+S` | Guardar la letra |
| `↑` `↓` | Volumen | `I` `O` | Marcar inicio y fin del recorte |
| `M` | Silenciar | `P` | Escuchar la selección |
| `S` | Aleatorio | `F` | Letra a pantalla completa |
| `R` | Repetir | `L` | Marcar favorita |
| | | `?` | Ver todos los atajos |

---

## 🧠 Cómo Funciona la Sincronización

```mermaid
flowchart TD
    A[🎵 Audio de la canción] --> B[Demucs v4 / htdemucs]
    B -->|Voz| C[🎤 Pista vocal .FLAC]
    B -->|Música| D[🎹 Pista instrumental .FLAC]

    C --> E[VAD: omitir silencios]
    E --> G[Whisper Timestamped]
    H[📄 Letra guardada] --> K[Alineación palabra a palabra]
    G -->|Palabras con tiempos| K

    L[🌐 Tiempos por verso de LRCLIB] -->|Recoloca versos desfasados| K
    K --> Q{Calidad}
    Q -->|Alta o buena| I[📊 JSON con tiempos por palabra]
    Q -->|A revisar o baja| R[Aviso: volver a sincronizar]

    I --> J[🎤 Karaoke en el reproductor]
    I --> V[🎬 Generador de video]
    I --> X[📝 LRC, SRT y VTT]
    D --> J
```

---

## 🛠️ Tecnologías Utilizadas

| Capa | Tecnologías | Para qué |
| :--- | :--- | :--- |
| **Frontend** | JavaScript (ES Modules), HTML5, CSS3 | Interfaz de una sola página, sin frameworks ni compilación. |
| **Gráficos y audio web** | Web Audio API, Canvas 2D | Análisis del sonido en tiempo real e iluminación del fondo. |
| **Backend** | Python 3.14, FastAPI, Uvicorn, Pydantic v2 | API local, cola de tareas y entrega de audio y video. |
| **Reconocimiento de voz** | OpenAI Whisper, Whisper-Timestamped, PyTorch | Tiempos de cada palabra. |
| **Audio** | Demucs v4, Auditok, FFmpeg, NumPy, SciPy | Separación de voz, silencios, recortes y medición de volumen. |
| **Video** | Pillow, MoviePy, FFmpeg | Dibujo cuadro a cuadro y exportación MP4. |
| **Fuentes externas** | yt-dlp, LRCLIB, Deezer, iTunes, Spotify Web API | Descargas, letras, portadas y recomendaciones. |
| **Paquetes** | uv | Dependencias bloqueadas en `uv.lock`. |

---

## ⚙️ Instalación y Puesta en Marcha

### Prerrequisitos
* **Python 3.14+**
* [uv](https://docs.astral.sh/uv/) para gestionar las dependencias
* **FFmpeg** (con `ffprobe`) disponible en el `PATH`

### 1. Clonar el repositorio
```bash
git clone https://github.com/MichaelTaboada2003/music-lab.git
cd music-lab
```

### 2. Instalar las dependencias
```bash
uv sync
```

### 3. Iniciar la app
El lanzador arranca el servidor y abre el navegador:
```bash
uv run python music_lab.py
```

Para desarrollar, con recarga automática:
```bash
uv run uvicorn app:app --reload
```

La aplicación queda en `http://127.0.0.1:8000`. La primera sincronización tarda más, porque descarga los modelos de Whisper y Demucs.

### 4. Conectar Spotify (opcional)
Solo hace falta para la sección Descubrir.

1. Crea una app en el [panel de desarrolladores de Spotify](https://developer.spotify.com/dashboard).
2. Registra `http://127.0.0.1:8000/callback` como *Redirect URI*.
3. Añade en *User Management* la cuenta de Spotify que vayas a usar; sin esto, Spotify responde con un error 403.
4. Crea un archivo `.env` en la raíz del proyecto:

```env
SPOTIFY_CLIENT_ID=tu_client_id
SPOTIFY_CLIENT_SECRET=tu_client_secret
```

### Variables de entorno

Todas son opcionales y pueden ir en `.env`.

| Variable | Por defecto | Para qué |
| :--- | :--- | :--- |
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | — | Credenciales de tu app de Spotify. |
| `APP_HOST`, `APP_PORT` | `127.0.0.1`, `8000` | Dirección y puerto del lanzador `music_lab.py`. |
| `APP_BASE_URL` | `http://127.0.0.1:8000` | Dirección pública de la app. Si la cambias, la *Redirect URI* de Spotify pasa a ser `APP_BASE_URL/callback`. |
| `MUSIC_LAB_WHISPER_DEVICE` | automático | Fuerza dónde corre Whisper: `cpu` o `mps`. |

### Si YouTube rechaza las descargas (error 403)
Suele arreglarse actualizando yt-dlp:
```bash
uv lock --upgrade-package yt-dlp && uv sync
```

---

## 📁 Estructura del Proyecto

```text
music-lab/
├── app/                        # Backend FastAPI
│   ├── config.py               # Rutas, directorios y variables de entorno
│   ├── jobs.py                 # Tareas en background: cola, progreso y cancelación
│   ├── security.py             # Rechaza escrituras de otras webs hacia la app local
│   ├── utils.py                # Rutas de cada canción y funciones auxiliares
│   └── routers/                # Endpoints agrupados por dominio
│       ├── audio_quality.py    # Soundcheck
│       ├── frontend.py         # Página principal, icono y manifiesto
│       ├── karaoke.py          # Sincronización, instrumental y exportación de letras
│       ├── library.py          # Administrar biblioteca y papelera
│       ├── songs.py            # Descarga, recorte, letra, portada y ficha
│       ├── spotify.py          # OAuth y datos de Spotify
│       ├── system.py           # Estado de herramientas y disco
│       └── video.py            # Vista previa, exportación y galería de videos
├── static/                     # Frontend (JavaScript y CSS sin frameworks)
│   ├── index.html
│   ├── style.css
│   └── js/
│       ├── main.js             # Punto de entrada
│       ├── nav.js              # Navegación entre secciones
│       ├── api.js              # Cliente HTTP y seguimiento de tareas
│       ├── activity.js         # Panel de tareas en marcha
│       ├── commands.js         # Paleta de comandos y atajos
│       ├── player.js           # Reproductor, biblioteca y cola
│       ├── karaoke.js          # Letra en vivo
│       ├── visualizer.js       # Luces del fondo
│       ├── lyrics.js           # Editor de letras
│       ├── trim.js             # Recortes
│       ├── studio.js           # Estudio de video y vista previa
│       ├── videos.js           # Galería de videos
│       ├── discover.js         # Spotify
│       ├── manage.js           # Administrar biblioteca
│       ├── dropdown.js         # Desplegables con buscador
│       ├── format.js           # Formato de tiempos y tamaños
│       └── ui.js               # Avisos y confirmaciones
├── assets/fonts/               # Manrope y Space Grotesk para el video (licencia OFL)
├── docs/screenshots/           # Capturas de este README
├── tests/                      # Pruebas automatizadas
├── music_lab.py                # Lanzador: servidor y navegador
├── audio_downloader.py         # Descarga de audio con yt-dlp
├── audio_quality.py            # Medición de volumen (EBU R128)
├── audio_trim.py               # Recorte de audio con FFmpeg
├── clip_lyrics.py              # Letra y karaoke heredados por los recortes
├── library_artwork.py          # Portadas: búsqueda, extracción y miniaturas
├── library_manager.py          # Inventario, limpieza y papelera
├── library_metadata.py         # Título, artista y favoritas
├── lyrics_catalog.py           # Letras automáticas desde LRCLIB
├── lyrics_export.py            # Exportación LRC, SRT y VTT
├── lyrics_sync.py              # Sincronización con Whisper
├── vocal_separator.py          # Voz e instrumental con Demucs
├── media_probe.py              # Duración y etiquetas, con caché en disco
├── waveform.py                 # Forma de onda para Recortar
├── tiktok_generator.py         # Exportación de video
├── player_video.py             # Formato Reproductor
├── lyric_styles.py             # Formatos Terminal y Color
└── video_library.py            # Datos y portadas de los videos generados
```

Tu música y todo lo que genera la app (`canciones/`, `letras/`, `vocals/`, `videos/` y `.papelera/`) se queda en tu equipo: Git ignora esas carpetas.

---

## 🧪 Ejecución de Pruebas

```bash
uv run --with pytest python -m pytest -q
```

---

## 📄 Licencia

Este proyecto está bajo la [Licencia MIT](LICENSE). Las tipografías de `assets/fonts/` se distribuyen bajo la SIL Open Font License, incluida junto a ellas.
