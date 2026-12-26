#!/usr/bin/env bash
set -euo pipefail
SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HOME/.local/opt/kelime-odak"
DESKTOP="$HOME/.local/share/applications/kelime-odak.desktop"

if ! command -v pacman >/dev/null 2>&1; then
    echo "Bu yükleyici Manjaro / Arch Linux içindir." >&2
    exit 1
fi

MISSING=()
python3 -c 'import PySide6.QtWidgets' >/dev/null 2>&1 || MISSING+=(pyside6)
python3 -c 'import pymupdf' >/dev/null 2>&1 || MISSING+=(python-pymupdf)
command -v pdfinfo >/dev/null 2>&1 || MISSING+=(poppler)
command -v tesseract >/dev/null 2>&1 || MISSING+=(tesseract)
if ! (command -v tesseract >/dev/null 2>&1 && tesseract --list-langs 2>/dev/null | grep -qx tur); then
    MISSING+=(tesseract-data-tur)
fi
if ! (command -v tesseract >/dev/null 2>&1 && tesseract --list-langs 2>/dev/null | grep -qx eng); then
    MISSING+=(tesseract-data-eng)
fi
if ((${#MISSING[@]} > 0)); then
    echo "Eksik Manjaro paketleri: ${MISSING[*]}"
    sudo pacman -S --needed "${MISSING[@]}"
fi

(cd "$SOURCE_DIR" && python3 -m unittest -v)
mkdir -p "$DEST" "$(dirname "$DESKTOP")"
install -m 644 "$SOURCE_DIR/kelime_odak.py" "$DEST/kelime_odak.py"
install -m 644 "$SOURCE_DIR/extractor.py" "$DEST/extractor.py"
install -m 644 "$SOURCE_DIR/okuma.py" "$DEST/okuma.py"
install -m 755 "$SOURCE_DIR/baslat.sh" "$DEST/baslat.sh"
install -m 644 "$SOURCE_DIR/LISANS.txt" "$DEST/LISANS.txt"
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Kelime Odak
GenericName=Hızlı Okuyucu
Comment=PDF, EPUB ve taranmış kitaplarda kelime kelime okuma
Exec=/usr/bin/bash "$DEST/baslat.sh" %f
Icon=accessories-text-editor
Terminal=false
Categories=Education;Office;
MimeType=application/pdf;application/epub+zip;text/plain;
StartupNotify=true
EOF
chmod 644 "$DESKTOP"
if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
fi
printf 'Kelime Odak 7.1 kuruldu. KDE menüsünde Kelime Odak diye ara.\n'
printf 'Kitaplık, önceki okuma konumunu ve notlarını korur.\n'
printf 'Hata günlüğü: ~/.local/state/kelime-odak/hata.log\n'
