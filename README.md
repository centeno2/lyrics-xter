# lyrics-xter

Letras sincronizadas de Spotify en la terminal.

## Requisitos

- Python 3.11+
- Spotify abierto
- Linux: `playerctl`
- Windows: no necesita `playerctl`

En Linux instala `playerctl`:

```bash
# Arch
sudo pacman -S playerctl

# Debian/Ubuntu
sudo apt install playerctl

# Fedora
sudo dnf install playerctl
```

## Instalacion

Linux:

```bash
./install.sh
```

Windows:

```powershell
.\install.ps1
```

Si el comando no aparece en la terminal, agrega esta carpeta al `PATH`:

- Linux: `~/.local/bin`
- Windows: `%USERPROFILE%\.local\bin`

## Uso

```bash
lyrics-xter
```

Para correrlo sin instalar:

```bash
# Linux
./run.sh
```

```powershell
# Windows
.\run.ps1
```

## Opciones

```bash
LYRICS_XTER_PLAYER=spotify lyrics-xter
LYRICS_XTER_OFFSET=0.25 lyrics-xter
```

En Linux puedes ver los reproductores disponibles con:

```bash
playerctl -l
```

## Problemas rapidos

- `playerctl no esta instalado`: instalalo.
- `Esperando una cancion`: abre Spotify y reproduce algo.
- `No se encontro letra`: esa cancion puede no estar en LRCLIB.
