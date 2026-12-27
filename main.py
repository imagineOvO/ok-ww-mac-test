if __name__ == '__main__':
    import logging
    try:
        import pyappify
    except ImportError:
        pyappify = None

    # Older CMD-only updaters write only inside data/apps/ok-ww.
    if pyappify is not None and hasattr(pyappify, 'install_portable_launcher') and pyappify.is_package_install():
        try:
            pyappify.install_portable_launcher()
        except (OSError, RuntimeError, ValueError) as error:
            logging.warning("Unable to install the portable launcher. The CMD still works. %s", error)

    from config import config
    from ok import OK

    ok = OK(config)
    ok.start()
