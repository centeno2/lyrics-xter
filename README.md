# lyrics-xter

lyrics-xter muestra letras sincronizadas de Spotify dentro de la terminal.

## Instalacion

### Linux

- `python3`
- `playerctl`
- Spotify con soporte MPRIS

En Arch:

```bash
sudo pacman -S playerctl
```

```bash
./install.sh
```

Si `~/.local/bin` no esta en tu `PATH`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

### Windows

- Python 3
- Spotify abierto

```powershell
.\install.ps1
```

Si `%USERPROFILE%\.local\bin` no esta en tu `PATH`, agregalo a tus variables de entorno.

Luego ejecuta `lyrics-xter`.
