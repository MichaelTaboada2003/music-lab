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
  <strong>Estación integral de producción musical, reproductor inmersivo HD y generador de videos reactivos con Inteligencia Artificial.</strong>
</p>

---

## 🌟 Descripción General

**Music Lab** es una plataforma web full-stack diseñada para amantes de la música, creadores de contenido y vocalistas. Combina un reproductor musical de estética *Glassmorphism* hiper-reactivo con potentes herramientas de inteligencia artificial para la separación de pistas, sincronización automática de letras a nivel de milisegundo y renderizado de videos dinámicos para redes sociales (TikTok, Reels, Shorts).

<p align="center">
  <img src="docs/screenshots/player_karaoke.png" alt="Music Lab - Reproductor Inmersivo y Modo Karaoke" width="95%" />
</p>

---

## 📸 Vistas de la Aplicación

| Reproductor & Modo Karaoke | Sincronización IA con Whisper & Demucs |
| :---: | :---: |
| <img src="docs/screenshots/player_karaoke.png" alt="Reproductor Inmersivo" width="100%" /> | <img src="docs/screenshots/video_studio_sync.png" alt="Sincronizador IA" width="100%" /> |
| **Iluminación acústica reactiva a 60 FPS y letras en vivo** | **Aislamiento vocal (Demucs) y alineación forzada** |

| Selección de Clip & Renderizado | Estilos Visuales & Modo Terminal |
| :---: | :---: |
| <img src="docs/screenshots/video_studio_clip.png" alt="Renderizado de Video" width="100%" /> | <img src="docs/screenshots/video_studio_styles.png" alt="Estilos Visuales" width="100%" /> |
| **Exportación vertical MP4 (1080x1920) para TikTok/Reels** | **Temas Glassmorphism, Cyberpunk Terminal y tipografías** |

---

## 🚀 Características Principales

### 🎧 1. Reproductor Musical Inmersivo & Iluminación Acústica
* **Motor Visual HD Reactivo (Web Audio API):** Iluminación ambiental volumétrica que analiza el espectro sonoro en tiempo real (graves, medios, agudos, RMS y transitorios) generando ondas de luz, velos cromáticos y ráfagas de brillo cinemáticas sin penalizar el rendimiento (60 FPS estables).
* **Adaptación Cromática Automática:** Extrae dinámicamente la paleta de colores de la carátula de cada canción e ilumina la interfaz en consonancia.
* **Apagado Inteligente en Pausa:** Al pausar, el canvas se limpia y suspende por completo, garantizando 0% de consumo de CPU y una interfaz sobria.
* **Soundcheck & Calidad de Audio:** Medición de rango dinámico, balance tonal y herramientas de calibración de ganancia por pista.
* **Gestión de Biblioteca & Fichas:** Búsqueda en tiempo real, edición de metadatos ID3 (título, artista) y persistencia local.
* **Recorte de Canciones (sección propia):** Línea de tiempo con tiradores arrastrables para marcar inicio y fin, escucha previa del tramo y exportación con fundidos como una canción nueva. El recorte es no destructivo: el archivo original nunca se modifica.
* **Recortes como Pistas de Pleno Derecho:** Cada recorte queda marcado en la biblioteca, así que la vista de Letras permite alternar entre **Canciones** y **Recortes** para escribir y sincronizar la letra de un fragmento por separado. Además heredan la carátula del tema original, incrustada en el propio archivo.

* **Paleta de Comandos (`⌘K` / `Ctrl+K`):** Busca cualquier canción sin distinguir tildes, salta entre secciones y ejecuta acciones del reproductor sin tocar el ratón.
* **Atajos de Teclado y Teclas Multimedia:** `Espacio` reproduce/pausa, `←` `→` saltan 5 s, `⇧←` `⇧→` cambian de pista, `↑` `↓` volumen, `M` silencio, `S` aleatorio, `R` repetición. Las teclas multimedia, los auriculares y el control del sistema funcionan vía Media Session.
* **Sesión Persistente:** Al volver a abrir la app retoma la última canción en el segundo exacto, con tu volumen y tus modos de aleatorio y repetición.
* **Letra Navegable:** Pulsar un verso de la letra sincronizada salta a ese punto de la canción.

* **Letra Automática al Descargar:** Cada canción nueva llega con su letra desde el catálogo abierto LRCLIB (también disponible con «Buscar letra automáticamente» en Letras).
* **Recortes con Letra Heredada:** Al recortar, el fragmento nace con los versos que suenan en él; si la canción completa ya estaba sincronizada, hereda también el karaoke sin volver a pasar Whisper.
* **Recortes Separados y Limpieza en un Clic:** Los recortes ya no aparecen en el reproductor: viven en «Recortar», con acceso directo a su letra y a crear el video, y un botón que manda a la papelera todos los que ya tienen video exportado.

* **Biblioteca a tu Manera:** Favoritas, filtros (karaoke, sin letra), orden por título, artista, fecha o duración, cola «a continuación» y aleatorio sin repeticiones. «Siguiente» respeta el filtro y el orden elegidos.
* **Letra a Pantalla Completa (`F`):** Tamaño ajustable y cuenta de entrada antes de que vuelva la voz tras un instrumental.
* **Velocidad y Temporizador:** De 0.5× a 2× sin cambiar el tono, y apagado a los 15, 30 o 60 minutos o al acabar la canción.
* **Tareas Siempre a la Vista:** Descargas, sincronizaciones y videos muestran su progreso desde cualquier sección, sobreviven a una recarga y se pueden cancelar. Las pesadas se ejecutan de una en una.
* **Atajos:** Pulsa `?` para ver la lista completa.

### 🎤 2. Sincronización Automática de Karaoke por IA
* **Alineación Forzada (Forced Alignment):** Utiliza **Whisper Timestamped** para mapear fonemas con la letra escrita, detectando el milisegundo exacto de inicio y fin de cada palabra.
* **Aislamiento Vocal con Demucs (htdemucs):** Separa la pista vocal de la instrumental mediante redes neuronales convolucionales profundas para una sincronización inmune al ruido de fondo o baterías fuertes.
* **Detección de Actividad de Voz (VAD):** Emplea **Auditok** para descartar silencios y optimizar el procesamiento.
* **Modo Karaoke en Vivo:** Pantalla dividida con reproducción instrumental y resaltado dinámico de la letra sincronizada en tiempo real.

* **Corregir sin Perder el Karaoke:** Si solo cambian erratas o saltos de línea, la letra conserva los tiempos ya calculados.
* **Exportación con Tiempos:** LRC, LRC por palabra, SRT y VTT desde la vista Letras.

### 🎬 3. Generador de Videos Verticales (TikTok / Reels / Shorts)
* **Exportación en Alta Definición (1080x1920):** Renderizado de fragmentos seleccionados en MP4 con sincronización lírica precisa.
* **Múltiples Formatos Visuales:**
  * **Estilo Reproductor (1920x1080):** El mismo reproductor de la web: luces con los colores de la carátula que se mueven con la música, tarjeta de cristal y letra centrada que se desplaza y se rellena palabra a palabra.
  * **Estilo Terminal:** Editor de código estilo Neovim: líneas numeradas, línea activa resaltada, cursor de bloque con brillo, barra de estado con modo, tiempo y progreso, y acabado CRT sutil.
  * **Estilo Color:** Póster tipográfico con el fondo y el color de letra que elijas (o una paleta sugerida): letra grande con relleno suave por palabra, desplazamiento animado entre versos, mini portada y progreso.
* **Biblioteca de videos:** Galería con portada real de cada video, búsqueda, filtros por formato y orden; vista previa al pasar el cursor, reproductor en ventana con navegación y acciones para descargar, mostrar en carpeta, renombrar y eliminar.
* **Administrar biblioteca:** Sección para ver qué ocupa cada canción (audio, letra, sincronización, voz e instrumental) y eliminar lo que ya no uses, por parte, por canción o en lote. Incluye resumen de espacio, detección de archivos sin canción y una papelera con "Deshacer" y restauración.
* **Vista previa fiel:** Los tres formatos se previsualizan con frames del mismo renderizador que exporta el video.
* **Personalización Total:** Tipografías configurables, escalas de texto y temas de color del Terminal (Terminal Signal, Medianoche Neon, Atardecer Pulse, Nube Frost).

### 🔍 4. Módulo Descubrir & Spotify Sync
* **Integración Spotify Web API:** Autenticación OAuth 2.0 para explorar canciones, álbumes y playlists populares.
* **Descarga Automática Multi-Fuente:** Descarga y conversión directa de audio a MP3 de alta fidelidad vía **yt-dlp** y **FFmpeg**.

---

## 🛠️ Tecnologías Utilizadas

| Capa / Dominio | Tecnologías | Propósito |
| :--- | :--- | :--- |
| **Frontend UI** | **Vanilla JavaScript (ES Modules)**, **HTML5 Semántico**, **CSS3 Moderno** | Arquitectura SPA reactiva sin dependencias pesadas, tokens de diseño y diseño *Glassmorphism*. |
| **Gráficos & Audio Web** | **Web Audio API**, **Canvas 2D Hardware-Accelerated** | Análisis FFT de 512 puntos, captura en tiempo real y renderizado de iluminación volumétrica a 60 FPS. |
| **Backend Core** | **Python 3.14+**, **FastAPI**, **Starlette**, **Uvicorn**, **Pydantic v2** | API REST asíncrona de alto rendimiento, gestión de colas de jobs en background y streaming de audio. |
| **Inteligencia Artificial** | **OpenAI Whisper**, **Whisper-Timestamped**, **PyTorch**, **Torchaudio** | Modelos de reconocimiento de voz y alineación temporal forzada de letras fonema a palabra. |
| **Procesamiento de Audio** | **Demucs v4 (htdemucs)**, **Auditok**, **SciPy**, **NumPy** | Separación de pistas (*source separation*), detección de actividad vocal (VAD) y transformada de Fourier. |
| **Motor de Video** | **MoviePy**, **Pillow (PIL)**, **ImageIO-FFmpeg**, **PyFiglet** | Dibujo cuadro a cuadro de elementos reactivos, tipografía dinámica y composición MP4. |
| **Herramientas & Extracción** | **yt-dlp**, **FFmpeg**, **Requests** | Descarga, demuxing y transcodificación de fuentes de audio online. |
| **Entorno & Paquetes** | **uv (Astral)** | Gestor de paquetes ultrarrápido y resolución determinista de dependencias (`uv.lock`). |

---

## 🧠 Arquitectura del Pipeline de Sincronización IA

```mermaid
flowchart TD
    A[🎵 Audio Original de la Canción] --> B[Demucs v4 / htdemucs]
    B -->|Aislar Voz| C[🎤 Pista Vocal Limpia .WAV]
    B -->|Aislar Música| D[🎹 Pista Instrumental .WAV]
    
    C --> E[Auditok VAD]
    E -->|Eliminar Silencios| F[Audio Vocal Optimizado]
    
    F --> G[Whisper Timestamped]
    H[📄 Letra Oficial del Usuario] --> G
    
    G -->|Alineación Forzada| I[📊 JSON con Marcas Temporales por Milisegundo]
    
    I --> J[🎤 Modo Karaoke en Vivo en Reproductor]
    I --> K[🎬 Generador de Video TikTok/Reels]
    D --> J
```

---

## ⚙️ Instalación y Puesta en Marcha

### Prerrequisitos
* **Python 3.14+**
* [uv](https://docs.astral.sh/uv/) (Gestor de paquetes de Python recomendado)
* **FFmpeg** instalado y disponible en el `PATH` del sistema.

### 1. Clonar el Repositorio
```bash
git clone https://github.com/MichaelTaboada2003/music-lab.git
cd music-lab
```

### 2. Sincronizar Dependencias
Instala todas las dependencias bloqueadas en el entorno virtual mediante `uv`:
```bash
uv sync
```

### 3. Configuración de Entorno (Opcional para Spotify)
Crea un archivo `.env` en la raíz del proyecto si deseas usar la integración con Spotify:
```env
SPOTIFY_CLIENT_ID=tu_client_id
SPOTIFY_CLIENT_SECRET=tu_client_secret
SPOTIFY_REDIRECT_URI=http://127.0.0.1:8000/api/spotify/callback
```

### 4. Iniciar el Servidor
Puedes arrancar el backend con FastAPI:
```bash
uv run uvicorn app:app --reload
```

O iniciar con el lanzador automático que abre la aplicación en tu navegador:
```bash
uv run python music_lab.py
```

La aplicación estará disponible en `http://127.0.0.1:8000`.

---

## 📁 Estructura del Proyecto

```text
music-lab/
├── app/                        # Backend FastAPI
│   ├── config.py               # Rutas, directorios y variables de entorno
│   ├── jobs.py                 # Tareas en background: cola, progreso y cancelación
│   ├── security.py             # Rechaza escrituras de otras webs hacia la app local
│   ├── utils.py                # Funciones auxiliares de sanitización y formato
│   └── routers/                # Endpoints agrupados por dominio
│       ├── audio_quality.py    # Soundcheck y análisis de calidad
│       ├── frontend.py         # Servidor de vistas y biblioteca
│       ├── karaoke.py          # Separación vocal y sincronización
│       ├── songs.py            # Descarga, recorte, carátulas y metadatos
│       ├── spotify.py          # OAuth y búsqueda en Spotify
│       ├── system.py           # Estado de herramientas y disco
│       └── video.py            # Renderizado y exportación de video
├── docs/                       # Documentación y recursos gráficos
│   └── screenshots/            # Capturas de la interfaz y demostraciones
├── static/                     # Frontend SPA (Vanilla JS + CSS)
│   ├── index.html              # Estructura principal
│   ├── style.css               # Sistema de diseño y Glassmorphism UI
│   └── js/                     # Módulos ES6
│       ├── activity.js         # Panel de tareas en marcha
│       ├── api.js              # Cliente HTTP, caché de biblioteca y polling de jobs
│       ├── dropdown.js         # Desplegables accesibles con buscador
│       ├── discover.js         # Módulo de Spotify y recomendaciones
│       ├── karaoke.js          # Motor de letras en vivo
│       ├── lyrics.js           # Editor y gestor de letras
│       ├── main.js             # Punto de entrada de la SPA
│       ├── nav.js              # Enrutador por Hash
│       ├── player.js           # Lógica del reproductor y playlist
│       ├── trim.js             # Vista de recorte con línea de tiempo
│       ├── studio.js           # Flujo de trabajo del estudio de video
│       ├── ui.js               # Avisos, confirmaciones y un solo sonido a la vez
│       └── visualizer.js       # Motor de iluminación acústica Web Audio API
├── tests/                      # Suite de pruebas automatizadas
│   ├── test_audio_trim.py      # Pruebas de recorte y validación de rangos
│   ├── test_lyrics_sync.py     # Pruebas de alineación y VAD
│   └── test_tiktok_generator.py # Pruebas del renderizador de video
├── audio_downloader.py         # Extractor de audio vía yt-dlp
├── audio_quality.py            # Análisis de nivel sonoro y metadatos
├── audio_trim.py               # Recorte de fragmentos de audio con ffmpeg
├── library_artwork.py          # Extracción y redimensionado de carátulas
├── library_metadata.py         # Gestor de fichas técnicas JSON
├── lyrics_export.py            # Exportación LRC, SRT y VTT
├── lyrics_sync.py              # Pipeline Whisper + VAD + Alignment
├── media_probe.py              # Duración y etiquetas con caché en disco
├── waveform.py                 # Forma de onda para la vista Recortar
├── music_lab.py                # Lanzador de escritorio
├── pyproject.toml              # Definición de dependencias y proyecto
├── lyric_styles.py             # Renderizadores de los formatos Color y Terminal
├── player_video.py             # Renderizador del formato Reproductor
├── assets/fonts/               # Manrope y Space Grotesk (licencia OFL) para el video
├── video_library.py            # Metadatos, portadas y acciones de la biblioteca de videos
├── library_manager.py          # Inventario, papelera y limpieza de canciones, letras y stems
└── tiktok_generator.py         # Motor de generación de video con PIL/MoviePy
```

---

## 🧪 Ejecución de Pruebas

Para ejecutar la suite de pruebas unitarias y de integración:
```bash
PYTHONPATH=. uv run pytest
```

---

## 📄 Licencia

Este proyecto está bajo la Licencia MIT. Consulta el archivo `LICENSE` para más detalles.
