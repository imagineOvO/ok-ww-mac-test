import sys

if sys.platform == 'darwin':
    from src.macos_support import _install_windll_shim
    _install_windll_shim()
