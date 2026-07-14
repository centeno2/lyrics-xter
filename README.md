# lyrics-xter

Aplicacion de terminal para Linux que detecta automaticamente la cancion actual de Spotify, busca su letra y la actualiza cada vez que cambias de tema.

## Caracteristicas

- Escucha cambios de pista con `playerctl`
- Detecta `Playing`, `Paused` y cuando Spotify no esta disponible
- Busca letras en `LRCLIB`
- Muestra letras sincronizadas si existen
- Resalta la linea activa conforme avanza la cancion
- Ajusta el contenido al ancho y alto disponibles de la terminal
- Detecta la pista aunque abras la app con Spotify en pausa o la cancion ya empezada
- Reintenta cargar la letra si al primer intento no estuvo disponible
- Convierte lineas cortas en un modo poster ASCII para hacerlas mas llamativas
- Si no hay timestamps, muestra la letra completa normal

## Requisitos

- Python 3.11+
- `playerctl`
- Spotify con soporte `MPRIS`

## Prueba Rapida

Desde la carpeta del proyecto:

```bash
./run.sh
```

Ese unico comando:

- crea `.venv` si no existe
- instala dependencias
- arranca `lyrics-xter`

## Instalacion

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

En Arch puedes instalar `playerctl` con:

```bash
sudo pacman -S playerctl
```

## Uso

```bash
./run.sh
```

Si quieres ajustar manualmente la sincronizacion:

```bash
LYRICS_XTER_OFFSET=0.20 ./run.sh
```

Usa valores positivos para adelantar la letra y negativos para retrasarla.

## Notas

- La app intenta usar letras sincronizadas cuando `LRCLIB` las tiene.
- Cuando hay letra sincronizada, centra el contexto cerca de la linea actual y la destaca visualmente.
- Si notas desfase, puedes afinarlo con `LYRICS_XTER_OFFSET`, por ejemplo `0.20` o `-0.15`.
- Algunas canciones no tendran letra o podrian requerir una coincidencia manual mejor en el futuro.
- Para salir usa `Ctrl+C`.
