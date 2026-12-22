"""Versao publica x versao de desenvolvimento.

A versao PUBLICA (o executavel distribuido) nao tem a Importacao Direta do
YouTube: baixar musica de terceiros num jogo publico e risco de termos de
uso e de direito autoral, e o executavel nem leva o ffmpeg. A versao de
desenvolvimento (rodando do codigo-fonte) mantem o fluxo.

Lido so' na carga/no menu, nunca dentro de um `ISystem`.
"""
from __future__ import annotations

import os
import sys

PUBLIC_BUILD_ENV = "HERTZ_PUBLIC_BUILD"
"""`HERTZ_PUBLIC_BUILD=1` simula a versao publica rodando do codigo-fonte
(conferir o menu sem gerar o executavel); `0` forca a de desenvolvimento."""


def is_public_build() -> bool:
    """`True` no executavel do PyInstaller (`sys.frozen`), a menos que a
    variavel de ambiente diga o contrario."""
    override = os.environ.get(PUBLIC_BUILD_ENV)
    if override is not None and override.strip() != "":
        return override.strip() not in ("0", "false", "nao")
    return bool(getattr(sys, "frozen", False))
