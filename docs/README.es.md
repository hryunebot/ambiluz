<div align="center">

<img src="../ambiluz/icon.svg" width="110" alt="Logo de Ambiluz">

# Ambiluz — Skydimo para Windows

**Una app más rápida y ligera para las luces de monitor Skydimo.**
Sincronización con la pantalla tipo Ambilight capturando por GPU, modo música, efectos e icono en la bandeja. Sin necesitar la app oficial.

[English](../README.md) · **Español** · ¿Usas Linux? → [skydimo-linux](https://github.com/SrNoelll/skydimo-linux)

<img src="img/demo.gif" width="640" alt="Vista previa en vivo de Ambiluz">

</div>

## ⚡ Instalación (una línea)

Abre **PowerShell** y pega:

```powershell
irm https://raw.githubusercontent.com/SrNoelll/skydimo-windows/main/install.ps1 | iex
```

No hace falta ser administrador. El instalador busca Python 3.10+ (o se ofrece a instalarlo con `winget`), crea un
entorno privado en `%LOCALAPPDATA%\Ambiluz`, añade **Ambiluz** al menú Inicio y el comando `ambiluz`, y lo arranca con
Windows (se desactiva con una casilla). Conecta la tira: se detecta sola.

> **Cierra antes la app oficial de Skydimo** (y quítala del inicio): Windows solo deja usar la tira a un programa.

Desinstalar (tus ajustes en `%APPDATA%\Ambiluz` se conservan):

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/SrNoelll/skydimo-windows/main/install.ps1))) -Uninstall
```

## ✨ Funciones

- 🖥 **Sincronizar pantalla (Ambilight):** pantalla completa, mitad superior / inferior / izquierda / derecha y **modo
  película**. **Detección automática de bandas negras**, suavizado, saturación, gamma y profundidad. Captura con
  **DXGI Desktop Duplication** por GPU (~4 ms por fotograma, funciona con juegos en ventana sin bordes) y pasa sola a GDI
  en equipos donde DXGI no funciona. Cualquier monitor, y lo recuerda.
- 🎵 **Música:** reacciona a lo que suena en el PC (**WASAPI loopback**, cualquier salida) o al micrófono: **Espectro,
  Pulso, Vúmetro, Ondas, Arcoíris rítmico y Graves**.
- 🌈 **Flujo:** Arcoíris, Degradado, Aurora, Ola, Respiración, Ciclo de color, Destellos y Fuego, con 13 paletas.
- 🎨 **Monocromo:** selector de color con efectos Fijo, Respiración, Latido, Vela y Parpadeo.
- 🏇 **Carrera de luces (跑马灯):** Carrera de caballos, Marquesina, Cometa, Escáner y Bloques.
- 🔌 **Conectar y listo:** detecta el puerto COM y el **modelo**, y se reconecta si desenchufas la tira o tras suspender.
- 🛠 **Calibración:** identificar lados, recorrido LED a LED, pruebas RGB, dirección, desplazamiento, orden de color y
  balance de blancos.
- 🧰 **Integración con Windows:** bandeja del sistema, inicio con Windows, apagado al bloquear el PC, apagar la pantalla
  o suspender, fundidos suaves y línea de comandos. ~13 % de un núcleo mientras sincroniza.
- 🌍 **6 idiomas:** sigue el idioma de Windows, o elígelo en Ajustes.

## 🔦 Modelos compatibles

Tiras y barras Skydimo con el controlador USB **CH340** (`1a86:7523`): SK0121, SK0124, **SK0127**, SK0132, SK0134,
SK0149, SKA124/127/132/134, SK0L21/24/27/32/34, SK0201/0202/0204, SK0F01/F02, SK0402/0403. ¿Tu modelo no aparece?
Usa un diseño personalizado y [abre un issue](https://github.com/SrNoelll/skydimo-windows/issues/new?template=new_model.yml).

## ⌨️ Línea de comandos

```powershell
ambiluz --toggle           # encender/apagar
ambiluz --mode music       # sync | flow | mono | music | race
ambiluz --brightness 60
ambiluz --color ff6a00     # color fijo
ambiluz --probe            # detectar la tira (puerto COM, modelo, LEDs)
ambiluz --status           # estado de la app en JSON
```

## ❓ Problemas frecuentes

- **No encuentra la tira o dice «en uso por otro programa»:** cierra la app oficial de Skydimo (también desde la
  bandeja), OpenRGB, Prismatik… Ejecuta `ambiluz --probe`. Si no aparece ningún puerto COM, instala el driver CH340
  ([CH341SER](https://www.wch-ic.com/downloads/CH341SER_EXE.html)).
- **La pantalla sale negra:** en Sincronizar pantalla pulsa **Elegir otra pantalla…** hasta llegar al monitor con los
  LEDs. En juegos usa pantalla completa sin bordes; si sigue fallando, pon `"capture_backend": "gdi"` en
  `%APPDATA%\Ambiluz\config.json`. El vídeo con DRM (Netflix en el navegador) se ve negro en cualquier captura.
- **Izquierda y derecha cambiadas:** Ajustes → Calibración → **Identificar lados** (izquierda roja, arriba verde,
  derecha azul) y cambia la **Dirección**.
- **Ajustes y registro:** `%APPDATA%\Ambiluz\config.json` y `%APPDATA%\Ambiluz\ambiluz.log`.

## ⚖️ Licencia

[GPL-3.0-or-later](../LICENSE). Proyecto independiente y no oficial, **sin relación con Skydimo**.
