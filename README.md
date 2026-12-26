# IPTV autoactualizable (afidani/iptv)

Configuración lista para subir a `https://github.com/afidani/iptv` que genera y actualiza automáticamente cada 12 horas una lista M3U legal (canales abiertos/públicos de `iptv-org` y tus archivos heredados `iptv` / `iptv.ca`) sin necesidad de mantener un servidor encendido en casa.

## Países incluidos (en orden)

1. `01 - Argentina` (`playlists/ar.m3u`)
2. `02 - Canadá` (`playlists/ca.m3u`)
3. `03 - USA` (`playlists/us.m3u`)
4. `04 - Irán` (`playlists/ir.m3u`)
5. `05 - España` (`playlists/es.m3u`)
6. `06 - Italia` (`playlists/it.m3u`)
7. `07 - Francia` (`playlists/fr.m3u`)
8. `08 - Alemania` (`playlists/de.m3u`)
9. `09 - Reino Unido` (`playlists/gb.m3u`)

## Estructura de archivos

```text
config/countries.json               # Orden de países, etiquetas, fuentes y URLs EPG
scripts/build_playlist.py           # Descarga, deduplica, verifica HTTP y genera M3U/STATUS.md
.github/workflows/update-playlist.yml  # Automatización cada 12 h en GitHub Actions
playlists/.gitkeep                  # Carpeta para las listas individuales por país
playlist.m3u                        # Se crea automáticamente (lista combinada)
STATUS.md                           # Se crea automáticamente (conteo y fecha UTC)
```

---

## 1. Subir los archivos al repositorio

Puedes hacerlo desde la web de GitHub o usando `git` desde tu computadora:

### Opción A: Con Git (recomendada)

```bash
git clone https://github.com/afidani/iptv.git
cd iptv
# Copia el contenido de este paquete dentro de la carpeta del repo
git add .github config scripts playlists README.md .gitignore
git commit -m "feat: add automated IPTV playlist builder"
git push origin main
```

> Si tu rama principal se llama `master` en lugar de `main`, usa `git push origin master` y cambia `main` por `master` en las URLs de más abajo.

### Opción B: Desde la web de GitHub

Usa **Add file → Create new file** para crear cada archivo respetando exactamente sus rutas (incluyendo `.github/workflows/update-playlist.yml`). Tus archivos existentes `iptv` e `iptv.ca` pueden quedarse en la raíz: el script los toma como semillas heredadas opcionales.

---

## 2. Activar permisos de escritura en GitHub Actions

1. Ve a **Settings → Actions → General** en tu repositorio.
2. En **Workflow permissions**, selecciona **Read and write permissions**.
3. Pulsa **Save**.
4. Ve a la pestaña **Actions**, selecciona **Update IPTV Playlist** y pulsa **Run workflow** para generar la primera versión de `playlist.m3u`, `playlists/` y `STATUS.md`.

---

## 3. URLs directas para Formuler Z10 y Firestick

Una vez ejecutado el primer workflow, pega cualquiera de estas URLs en tu reproductor:

### Lista completa (los 9 países en orden)

```text
https://raw.githubusercontent.com/afidani/iptv/main/playlist.m3u
```

### Listas individuales por país

- Argentina: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/ar.m3u`
- Canadá: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/ca.m3u`
- USA: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/us.m3u`
- Irán: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/ir.m3u`
- España: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/es.m3u`
- Italia: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/it.m3u`
- Francia: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/fr.m3u`
- Alemania: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/de.m3u`
- Reino Unido: `https://raw.githubusercontent.com/afidani/iptv/main/playlists/gb.m3u`

### Configuración rápida en cada dispositivo

- **Formuler Z10 (MyTVOnline2 / MyTVOnline3):** `Connections → Add Playlist → M3U URL`, pega la URL de `playlist.m3u` y activa la actualización periódica.
- **Firestick (TiviMate):** `Settings → Playlists → Add playlist → M3U Playlist`, pega la URL y deja activo `Update playlist on app start` o cada 12/24 horas.
- **Firestick (Kodi + PVR IPTV Simple Client):** Configura `Location: Remote Path (Internet Address)`, pega la URL en `M3U Play List URL` y reinicia Kodi.

---

## 4. Nota importante sobre EPG (Guía de programación)

Los enlaces heredados con formato `https://iptv-org.github.io/epg/guides/...` devuelven **404** porque el proyecto `iptv-org` dejó de publicar guías precompiladas en GitHub Pages.

- El archivo `config/countries.json` mantiene los campos `epg_urls` listos para editar en un solo lugar.
- Si quieres guía de programación activa, reemplaza esas URLs por fuentes XMLTV vigentes desde el índice oficial de colaboradores de `iptv-org/epg`: `https://github.com/iptv-org/epg/blob/master/GUIDES.md`.
- Si prefieres no enviar cabecera `x-tvg-url` mientras tanto, cambia `"epg_enabled": false` en `config/countries.json`.

---

## 5. Uso con repositorio privado

Si cambias `afidani/iptv` a **Private**:

- Las URLs `raw.githubusercontent.com/...` dejarán de abrirse sin autenticación en MyTVOnline, TiviMate o Kodi.
- Tienes dos opciones:
  1. **Publicar solo la salida con GitHub Pages** (disponible según tu plan de GitHub) para exponer una URL HTTPS sin hacer público el historial del repositorio.
  2. **Usar un Fine-grained Personal Access Token** de solo lectura (`Contents: Read`) para consultar la API/raw desde un reproductor o proxy compatible con cabeceras de autorización.
- Para uso doméstico con listas de canales abiertos/públicos, mantener el repo público es la opción más simple y compatible con Formuler Z10 y Firestick.

---

## 6. Probar en local (opcional)

El script usa únicamente la biblioteca estándar de Python 3 (sin instalar paquetes adicionales):

```bash
python3 scripts/build_playlist.py --help
python3 scripts/build_playlist.py --skip-probe   # Genera las listas sin esperar verificación HTTP
python3 scripts/build_playlist.py --include-free-tv  # Incluye coincidencias de Free-TV/IPTV
```
