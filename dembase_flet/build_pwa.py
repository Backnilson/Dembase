"""
=============================================================================
DemBase v3 — build_pwa.py
Script oficial de compilação estática do PWA (Flet 1.0.1 + Pyodide/WASM).
Gera o diretório 'dist/' pronto para publicação no Cloudflare Workers / Pages,
Vercel ou GitHub Pages, com:
- Nome configurado como "DemBase Finanças"
- Ícones personalizados (192, 512, maskable e apple-touch-icon)
- manifest.json com shortcut 1-toque para /voz
- manifest-voz.json + dist/voz/index.html para atalho standalone 1-toque (Android/iOS)
- 200.html e 404.html para SPA routing nativo (sem loops de redirecionamento)
=============================================================================
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))
ASSETS_DIR = os.path.join(CURRENT_DIR, "assets")
ICONS_DIR = os.path.join(ASSETS_DIR, "icons")
DIST_DIR = os.path.join(PROJECT_ROOT, "dist")

# Allowlist estrita de arquivos/pastas de runtime incluídos no staging do PWA.
# Garante que .env*, Arquivos/, scripts/, migrations/, *.sql, *.xlsx, tests/,
# test_*.py, run_migrations.py, seed_demo_user.py e *.bat NUNCA entrem em dist/app.tar.gz.
PWA_ALLOWLIST_FILES = (
    "main.py",
    "requirements.txt",
)
PWA_ALLOWLIST_DIRS = (
    "core",
    "services",
    "views",
    "assets",
)
PWA_IGNORE_PATTERNS = (
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".pytest_cache",
    ".flet",
    ".env",
    ".env.*",
    "*.sql",
    "*.xlsx",
    "*.bat",
    "*.pem",
    "*.key",
    "*.db",
    "*.sqlite*",
    "backup_*.json",
    "test_*.py",
    "_teste_*.py",
    "tests",
    "Arquivos",
    "scripts",
    "migrations",
    "run_migrations.py",
    "seed_demo_user.py",
    "build_pwa.py",
)


def montar_staging_pwa(origem_dir: str, staging_dir: str) -> list[str]:
    """
    Copia somente os arquivos/diretórios da allowlist de runtime para `staging_dir`,
    impedindo vazamento de dados pessoais, segredos, migrations ou scripts em `app.tar.gz`.
    Retorna a lista relativa dos itens copiados no nível raiz do staging.
    """
    os.makedirs(staging_dir, exist_ok=True)
    copiados: list[str] = []
    ignore_fn = shutil.ignore_patterns(*PWA_IGNORE_PATTERNS)

    for nome_arq in PWA_ALLOWLIST_FILES:
        src = os.path.join(origem_dir, nome_arq)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(staging_dir, nome_arq))
            copiados.append(nome_arq)

    for nome_dir in PWA_ALLOWLIST_DIRS:
        src_dir = os.path.join(origem_dir, nome_dir)
        if os.path.isdir(src_dir):
            dst_dir = os.path.join(staging_dir, nome_dir)
            shutil.copytree(src_dir, dst_dir, ignore=ignore_fn)
            copiados.append(nome_dir)

    return copiados


def _gerar_html_atalho_voz(html_index: str) -> str:
    """
    Adapta `index.html` para `dist/voz/index.html`:
      - Aponta `<link rel="manifest" href="/manifest-voz.json">`
      - Define `<meta name="apple-mobile-web-app-title" content="DemBase Voz">`
      - Ajusta `<title>` para `DemBase Voz`
    Garante que 'Adicionar à Tela de Início' em `/voz` no Android e iOS crie
    um ícone standalone 1-toque abrindo diretamente em `/voz`.
    """
    html = str(html_index or "")

    # Substitui ou injeta link do manifest para /manifest-voz.json
    if re.search(r'<link[^>]+rel=["\']manifest["\'][^>]*>', html, flags=re.IGNORECASE):
        html = re.sub(
            r'<link[^>]+rel=["\']manifest["\'][^>]*>',
            '<link rel="manifest" href="/manifest-voz.json">',
            html,
            count=1,
            flags=re.IGNORECASE,
        )
    elif "</head>" in html.lower():
        html = re.sub(
            r"</head>",
            '  <link rel="manifest" href="/manifest-voz.json">\n</head>',
            html,
            count=1,
            flags=re.IGNORECASE,
        )

    # Substitui ou injeta apple-mobile-web-app-title
    if re.search(r'<meta[^>]+name=["\']apple-mobile-web-app-title["\'][^>]*>', html, flags=re.IGNORECASE):
        html = re.sub(
            r'<meta[^>]+name=["\']apple-mobile-web-app-title["\'][^>]*>',
            '<meta name="apple-mobile-web-app-title" content="DemBase Voz">',
            html,
            count=1,
            flags=re.IGNORECASE,
        )
    elif "</head>" in html.lower():
        html = re.sub(
            r"</head>",
            '  <meta name="apple-mobile-web-app-title" content="DemBase Voz">\n</head>',
            html,
            count=1,
            flags=re.IGNORECASE,
        )

    # Ajusta <title>
    if re.search(r"<title>.*?</title>", html, flags=re.IGNORECASE | re.DOTALL):
        html = re.sub(
            r"<title>.*?</title>",
            "<title>DemBase Voz</title>",
            html,
            count=1,
            flags=re.IGNORECASE | re.DOTALL,
        )

    return html


def aplicar_pos_processamento_pwa(dist_dir: str, assets_dir: str) -> dict[str, str]:
    """
    Executa o pós-processamento determinístico em `dist_dir` após `flet publish`:
      1. Copia ícones customizados e `apple-touch-icon-192.png`
      2. Preserva `assets/manifest.json` (com shortcuts `/voz`) e copia `assets/manifest-voz.json`
      3. Copia `favicon.png`
      4. Gera `200.html` e `404.html` para SPA fallback
      5. Gera `dist/voz/index.html` apontando para `/manifest-voz.json` (atalho 1-toque Android/iOS)
    Retorna um dicionário com os caminhos principais gerados.
    """
    icons_dir = os.path.join(assets_dir, "icons")
    dist_icons = os.path.join(dist_dir, "icons")
    os.makedirs(dist_icons, exist_ok=True)

    if os.path.isdir(icons_dir):
        for item in os.listdir(icons_dir):
            src = os.path.join(icons_dir, item)
            dst = os.path.join(dist_icons, item)
            if os.path.isfile(src):
                shutil.copy2(src, dst)

        src_apple = os.path.join(icons_dir, "apple-touch-icon.png")
        if os.path.exists(src_apple):
            shutil.copy2(src_apple, os.path.join(dist_icons, "apple-touch-icon-192.png"))

    # Preserva manifest.json oficial (evita sobrescrita genérica do flet publish)
    manifest_src = os.path.join(assets_dir, "manifest.json")
    manifest_dst = os.path.join(dist_dir, "manifest.json")
    if os.path.exists(manifest_src):
        shutil.copy2(manifest_src, manifest_dst)

    # Copia manifest-voz.json dedicado ao atalho 1-toque /voz
    manifest_voz_src = os.path.join(assets_dir, "manifest-voz.json")
    manifest_voz_dst = os.path.join(dist_dir, "manifest-voz.json")
    if os.path.exists(manifest_voz_src):
        shutil.copy2(manifest_voz_src, manifest_voz_dst)

    # Copiar favicon
    fav_src = os.path.join(assets_dir, "favicon.png")
    if os.path.exists(fav_src):
        shutil.copy2(fav_src, os.path.join(dist_dir, "favicon.png"))

    # Gerar 200.html, 404.html e dist/voz/index.html a partir de index.html
    idx_src = os.path.join(dist_dir, "index.html")
    voz_idx_dst = os.path.join(dist_dir, "voz", "index.html")
    if os.path.exists(idx_src):
        shutil.copy2(idx_src, os.path.join(dist_dir, "200.html"))
        shutil.copy2(idx_src, os.path.join(dist_dir, "404.html"))

        with open(idx_src, "r", encoding="utf-8") as f:
            html_index = f.read()
        html_voz = _gerar_html_atalho_voz(html_index)
        os.makedirs(os.path.dirname(voz_idx_dst), exist_ok=True)
        with open(voz_idx_dst, "w", encoding="utf-8") as f:
            f.write(html_voz)

    return {
        "manifest": manifest_dst,
        "manifest_voz": manifest_voz_dst,
        "voz_index": voz_idx_dst,
    }


def main():
    print("==================================================================")
    print("DEMBASE v3 — INICIANDO BUILD DO PWA ESTÁTICO (FLET 1.0.1)")
    print("==================================================================")

    # Limpeza prévia para evitar recursão no empacotamento
    for pasta_antiga in [os.path.join(CURRENT_DIR, "dist"), DIST_DIR]:
        if os.path.exists(pasta_antiga):
            shutil.rmtree(pasta_antiga, ignore_errors=True)

    # 1. Certifica que os ícones foram gerados
    icone_192 = os.path.join(ICONS_DIR, "icon-192.png")
    if not os.path.exists(icone_192):
        print("\n[1/4] Gerando ícones PWA a partir do logo.svg...")
        script_icones = os.path.join(CURRENT_DIR, "scripts", "gerar_icones_pwa.py")
        subprocess.run([sys.executable, script_icones], check=True)
    else:
        print("\n[1/4] Ícones PWA já presentes em assets/icons/.")

    # 2. Monta staging limpo (allowlist estrita) e executa o flet publish
    print("\n[2/4] Montando staging limpo (allowlist) e executando 'flet publish' com WebAssembly e CanvasKit...")
    flet_bin = shutil.which("flet")
    base_cmd = [flet_bin] if flet_bin else [sys.executable, "-c", "from flet.cli import main; main()"]
    with tempfile.TemporaryDirectory(prefix="dembase_pwa_stage_") as staging_dir:
        itens_stage = montar_staging_pwa(CURRENT_DIR, staging_dir)
        print(f"  Staging seguro preparado ({len(itens_stage)} entradas): {', '.join(itens_stage)}")
        main_py = os.path.join(staging_dir, "main.py")
        staging_assets = os.path.join(staging_dir, "assets")
        cmd = base_cmd + [
            "publish", main_py,
            "--distpath", DIST_DIR,
            "-a", staging_assets,
            "--app-name", "DemBase Finanças",
            "--app-short-name", "DemBase Finanças",
            "--app-description", "Controle financeiro pessoal com regra 50/30/20",
            "--pwa-background-color", "#0F172A",
            "--pwa-theme-color", "#0F172A",
            "--web-renderer", "canvaskit",
            "--route-url-strategy", "path"
        ]
        res = subprocess.run(cmd, check=True)
        if res.returncode != 0:
            print("[ERRO] Falha na compilação do flet publish.")
            sys.exit(1)

    # 3. Injeta ícones customizados, manifests 1-toque (/voz) e fallbacks SPA no dist
    print("\n[3/4] Injetando ícones, manifests 1-toque (/voz) e fallbacks SPA em dist/...")
    aplicar_pos_processamento_pwa(DIST_DIR, ASSETS_DIR)

    # 4. Verificação de integridade
    print("\n[4/4] Verificando integridade dos arquivos gerados em dist/:")
    arquivos_obrigatorios = [
        "index.html",
        "200.html",
        "404.html",
        "voz/index.html",
        "manifest.json",
        "manifest-voz.json",
        "flutter_service_worker.js",
        "app.tar.gz",
        "favicon.png",
        "icons/icon-192.png",
        "icons/icon-512.png"
    ]
    todos_ok = True
    for arq in arquivos_obrigatorios:
        caminho = os.path.join(DIST_DIR, arq)
        if os.path.exists(caminho):
            tamanho = os.path.getsize(caminho)
            print(f"  [OK] {arq:<30} ({tamanho:>10,} bytes)")
        else:
            print(f"  [FALHA] Arquivo obrigatório não encontrado: {arq}")
            todos_ok = False

    if todos_ok:
        print("\n==================================================================")
        print("BUILD PWA CONCLUÍDO COM 100% DE SUCESSO!")
        print(f"Diretório gerado: {DIST_DIR}")
        print("Pronto para publicação no Cloudflare Workers / Pages.")
        print("==================================================================")
    else:
        print("\n[AVISO] Alguns arquivos não foram encontrados no dist.")
        sys.exit(1)


if __name__ == "__main__":
    main()
