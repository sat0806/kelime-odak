#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
case "${1:-private}" in
    public|private) visibility="--${1:-private}" ;;
    *) echo "Kullanım: bash github.sh [private|public]" >&2; exit 2 ;;
esac
repo="${2:-kelime-odak}"
[[ "$repo" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || exit 2
if [[ -e .git ]]; then
    echo "Bu klasörde zaten Git deposu var. Mevcut depoda git status ve git remote -v ile durumu kontrol et." >&2
    exit 1
fi
gh auth status --hostname github.com >/dev/null || gh auth login --hostname github.com
export GH_HOST=github.com
owner="$(gh api user --jq .login)"
if gh repo view "$owner/$repo" >/dev/null 2>&1; then
    echo "$owner/$repo zaten var. Başka bir ad seç veya mevcut depoyu kullan." >&2
    exit 1
fi
git var GIT_AUTHOR_IDENT >/dev/null
git var GIT_COMMITTER_IDENT >/dev/null
python3 -m unittest -v
git init -b main
git add -- .gitignore README.md LISANS.txt KULLANIM.txt baslat.sh kur.sh github.sh kelime_odak.py okuma.py extractor.py test_okuma.py test_arayuz.py
git commit -m "Kelime Odak 7.1.0 — kalan ve toplam okuma süresi"
gh repo create "$owner/$repo" "$visibility" --source=. --remote=origin --push \
    --description "Manjaro KDE için çevrimdışı PDF, EPUB ve metin okuyucu"
