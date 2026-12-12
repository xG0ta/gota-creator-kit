# Gota Creator Kit ☔

Herramientas para Adobe Premiere Pro: reencuadre automático, edición de silencios, biblioteca local y subtítulos animados.

> Este repositorio muestra únicamente la versión actual para evitar confusiones. Las versiones anteriores están en los Releases de GitHub y no se recomiendan para instalaciones nuevas.

## Descarga correcta — versión 3.3.18

| Tu computadora | Descarga esto | Importante |
| --- | --- | --- |
| **Windows** | [Instalador completo para Windows — GotaCreatorKit-3.3.18-Windows.exe](https://github.com/xG0ta/gota-creator-kit/releases/download/v3.3.18/GotaCreatorKit-3.3.18-Windows.exe) | Recomendado. Instala el panel y el motor local. También elimina copias UXP antiguas antes de instalar. |
| **Premiere 2026 sin Creative Cloud** | [ZIP completo: EXE + CCX — GotaCreatorKit-3.3.18-Premiere-2026-sin-Creative-Cloud.zip](https://github.com/xG0ta/gota-creator-kit/releases/download/v3.3.18/GotaCreatorKit-3.3.18-Premiere-2026-sin-Creative-Cloud.zip) | Ejecuta primero el EXE y luego instala el CCX con un gestor compatible. Así también queda instalado el motor local. |
| **macOS** | [Instalador completo para macOS — GotaCreatorKit-3.3.18-macOS.zip](https://github.com/xG0ta/gota-creator-kit/releases/download/v3.3.18/GotaCreatorKit-3.3.18-macOS.zip) | Descomprime el ZIP completo y abre **Instalar Gota Creator Kit.app**. |
| **Premiere Pro 2021–2025.5** | [Gota Creator Kit Legacy 3.3.18 — ZXP](https://github.com/xG0ta/gota-creator-kit/releases/download/v3.3.18/GotaCreatorKit-Legacy-Premiere-2021-a-2025.5-3.3.18.zxp) | Para Premiere 2024 y anteriores. Instálalo con ZXP Installer. |

## Nuevo: Gota Subtítulos — app sin Premiere

Pone subtítulos animados (palabra destacada), un **título gracioso hecho con IA local** y **emojis** a cualquier video, sin abrir Premiere. Todo se procesa en tu computadora y el original no se modifica.

Nuevo: calidad «Máxima» con menos palabras equivocadas, la palabra destacada ya no se atora, eliges dónde guardar, estilos propios y **varios videos a la vez**.

| Tu computadora | Descarga esto |
| --- | --- |
| **Windows 10/11** | [GotaSubtitulos-1.1.3-Windows.zip](https://github.com/xG0ta/gota-creator-kit/releases/download/gota-subtitulos-v1.1.3/GotaSubtitulos-1.1.3-Windows.zip) |
| **Mac con Intel** | [GotaSubtitulos-1.1.3-macOS-Intel.zip](https://github.com/xG0ta/gota-creator-kit/releases/download/gota-subtitulos-v1.1.3/GotaSubtitulos-1.1.3-macOS-Intel.zip) |
| **Mac con Apple (M1, M2…)** | [GotaSubtitulos-1.1.3-macOS-AppleSilicon.zip](https://github.com/xG0ta/gota-creator-kit/releases/download/gota-subtitulos-v1.1.3/GotaSubtitulos-1.1.3-macOS-AppleSilicon.zip) |

Cómo abrirla, qué necesita el título con IA (Ollama) y qué hace cada estilo: [notas de Gota Subtítulos 1.1.3](https://github.com/xG0ta/gota-creator-kit/releases/tag/gota-subtitulos-v1.1.3).

## Novedades de 3.3.18

- **DaVinci Resolve:** arriba del panel ves el estado de tu licencia y puedes pegar tu clave y activarla ahí mismo. Sirve también para Premiere en la misma computadora.
- **Mac:** al actualizar se conserva tu licencia; ya no tienes que volver a escribir la clave.
- **Incluye lo de la 3.3.17:** el nivel de silencio que pongas se respeta tal cual, el modo automático reconoce la voz aunque haya ruido, y en DaVinci hay reels 9:16 y subtítulos animados.

## Novedades de 3.3.17

- **Nivel de silencio corregido (Premiere, Legacy y DaVinci):** el motor usaba -30 dB como tope aunque pusieras otro número. Ahora el nivel que escribas se usa tal cual.
- **Automático inteligente:** reconoce dónde hay voz, así encuentra pausas aunque el video tenga ruido o música de fondo.
- **Silencios más cortos:** la duración mínima ahora baja hasta 0.02 s.
- **DaVinci Resolve:** al analizar te dice a qué volumen suenan el fondo y la voz de tu clip, y te avisa si el nivel puede cortar palabras.
- **Reels 9:16 en DaVinci:** convierte los mejores momentos en líneas de tiempo verticales que siguen a quien habla.
- **Subtítulos animados en DaVinci:** transcribe tu línea de tiempo y pone los subtítulos en una pista nueva.

## Novedades de 3.3.16

- **DaVinci Resolve:** el mismo instalador agrega el panel en Workspace › Scripts › Gota Creator Kit (reinicia Resolve la primera vez). Usa tu misma licencia.
- **Quitar silencios en Resolve:** márcalos, quítalos en la misma línea de tiempo (antes guarda una copia «… (antes de Gota)») o crea una línea de tiempo nueva sin ellos. Incluye los niveles recomendados como en Premiere.
- **Mejores momentos en Resolve:** marcadores verdes y una línea de tiempo por momento.
- **Instalador de Mac:** ya no dice que el motor «no pudo iniciarse» cuando solo estaba tardando en arrancar la primera vez.

## Novedades de 3.3.15

- **Eliminar silencios:** Premiere rechazaba cada parte con voz al colocarla en la secuencia nueva («Parte 1: Invalid parameter»). Ahora se coloca el clip tal como lo da Premiere, igual que en los subtítulos y la Biblioteca.
- **Mejores momentos:** «Crear una secuencia por clip» usaba el mismo paso, así que también queda arreglado.
- Si alguna parte vuelve a fallar, el aviso dice si fue al marcar el clip o al colocarlo, y el detalle queda en «Reportar un error».

## Novedades de 3.3.14

- **Eliminar silencios arreglado:** en 3.3.12 y 3.3.13 el análisis se congelaba en «Leyendo la selección de Premiere…». Ya funciona otra vez, igual que «Crear secuencia sin silencios».
- **Mejores momentos (IA):** selecciona el clip largo, elige la duración de cada clip y cuántos quieres. Whisper y Ollama (en tu equipo, gratis) buscan historias, preguntas con respuesta, humor, opiniones fuertes y consejos, y descartan saludos y relleno.
- Cada momento empieza y termina en una frase completa, no se enciman y la IA los revisa uno por uno para que se entiendan sin contexto. Cada uno trae un título de dos líneas.
- **Marcar en la secuencia:** pone marcadores verdes con el título de cada momento, sin tocar tu edición.
- **Crear una secuencia por clip:** arma cada momento en su propia secuencia nueva, con la música y el B-roll recortados igual. Luego usa Reencuadre para hacerlos verticales.
- Sin Ollama abierto, los momentos se eligen por cantidad de conversación y el panel te lo avisa.
- Los selectores que aparecían en blanco (como «Otras pistas») ya muestran su opción.

## Novedades de 3.3.13

- **Otras pistas al quitar silencios:** la música, las imágenes y el B-roll de otras pistas se recortan igual que la voz, así todo sigue alineado en la secuencia nueva. Si prefieres solo la voz, elige «No incluirlas en la secuencia nueva» en «Otras pistas».
- **Marcar silencios:** pone marcadores rojos en cada silencio para que veas qué se va a quitar antes de crear la secuencia. «Quitar marcadores» los borra.
- Los textos y gráficos hechos en Premiere y las secuencias anidadas no se copian: el panel te dice cuántos se omitieron.
- **Reportar un error:** junta la versión, tu sistema y el final de los registros en un archivo en el Escritorio, lo copia y abre Instagram para mandarlo. No incluye tu nombre de usuario ni tus rutas.
- Tu secuencia original sigue sin tocarse.
- **Legacy (Premiere 2021–2025.5):** ahora avisa cuando hay una versión nueva y abre la descarga.

## Novedades de 3.3.12 (versión de prueba abierta)

- **Eliminar silencios rehecho:** ahora arma una secuencia NUEVA («… - sin silencios») solo con las partes con voz, una tras otra y sin huecos. Tu secuencia original no se modifica. Antes podía ir borrando lo que cortaba y terminar vacía.
- **Subtítulos:** se colocan con la función correcta de Premiere; cada línea va como un video transparente con la animación y la palabra destacada ya hechas (si falla, se usan imágenes como antes).
- Transcripción más precisa con el modelo grande (la primera vez descarga unos 1.6 GB) y elección de idioma.
- Las líneas se cortan en las pausas y la palabra destacada ya no se queda atorada en los silencios.
- Corrige la transcripción en instalaciones nuevas (fallaba con la versión actual de PyAV).
- Si encuentras un error, manda el mensaje que muestra el panel: incluye la ruta del registro de diagnóstico.

## Novedades de 3.3.11

- Corrige “No se pudo preparar el texto del subtítulo” en instalaciones completas.
- Windows y macOS ahora instalan Pillow, necesario para generar los PNG transparentes de los subtítulos.
- El motor registra y muestra la causa real si la preparación de un texto vuelve a fallar.
- Conserva la transcripción de videos largos por bloques y el cambio automático a modelos ligeros.
- Windows, macOS y Legacy comparten exactamente la versión 3.3.11.

## Cambios anteriores de 3.3.8

- Los subtítulos ya no dependen de MOGRT ni SVG: Premiere recibe PNG transparentes compatibles.
- Los instaladores eliminan copias antiguas de AutoFrame/Gota Creator Kit antes de copiar el panel nuevo.
- Windows, macOS y Legacy comparten exactamente la versión 3.3.8.

- Corrige todos los textos dañados por codificación UTF-8.
- Sustituye las imágenes SVG de subtítulos por PNG transparente compatible con Premiere.
- Alinea el panel, el motor local y los instaladores en la misma versión.

- Corrección de subtítulos: ya no se coloca el MOGRT original con “ESCRIBE TU SUBTÍTULO” cuando Premiere rechaza una copia personalizada. El panel informa el error en vez de ocultarlo y cada gráfico válido conserva el texto transcrito.

- Transcripción local por fragmentos de 90 segundos y consumo de memoria reducido para clips largos; el modelo se reutiliza y se limita a un solo hilo para evitar errores MKL.
- Los errores de transcripción quedan registrados con duración, modelo y archivo para facilitar soporte.

- Subtítulos: nueva plantilla editable con 12 controles, incluyendo texto, tamaño, color, trazo, sombra, glow y posición.
- Se eliminó el duplicado visual fuerte que podía aparecer detrás del texto animado.
- Se invalidó la caché antigua de gráficos para que el texto real de cada subtítulo no sea reemplazado por el marcador.
- Windows, macOS y Legacy se publican con el mismo número de versión.

## Instalación rápida

### Windows

1. Cierra Premiere Pro.
2. Ejecuta `GotaCreatorKit-3.3.18-Windows.exe`.
3. Abre Premiere y entra a **Ventana > Plugins de UXP > Gota Creator Kit**.

### macOS

1. Cierra Premiere Pro.
2. Descarga y descomprime por completo el ZIP.
3. Abre `Instalar Gota Creator Kit.app`; el instalador coloca directamente el panel y el motor local. Si macOS lo bloquea, usa clic derecho > **Abrir** y confirma en Privacidad y seguridad.
5. Reinicia Premiere y abre **Ventana > Plugins de UXP > Gota Creator Kit**.

### Premiere 2024 y anteriores

Instala el archivo ZXP mediante ZXP Installer. Esta edición Legacy está destinada a Premiere Pro 2021 (15.4) hasta 2025.5.
