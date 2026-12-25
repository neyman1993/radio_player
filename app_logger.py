import logging
import os
import platform
import sys
import threading
from logging.handlers import RotatingFileHandler

_CONFIGURED = False
_ENABLED = False
_FILE_HANDLER = None


def get_base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_log_file_path():
    return os.path.join(get_base_dir(), 'logs', 'radio_player.log')


def set_logging_enabled(enabled: bool):
    global _ENABLED, _FILE_HANDLER
    logger = logging.getLogger('radio_player')
    _ENABLED = bool(enabled)

    if not _ENABLED:
        logger.disabled = True
        if _FILE_HANDLER is not None:
            try:
                logger.removeHandler(_FILE_HANDLER)
                _FILE_HANDLER.close()
            except Exception:
                pass
            _FILE_HANDLER = None
        return

    logger.disabled = False
    logger.setLevel(logging.INFO)
    if _FILE_HANDLER is None:
        try:
            log_path = get_log_file_path()
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            handler = RotatingFileHandler(
                log_path,
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding='utf-8',
            )
            formatter = logging.Formatter(
                '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
                datefmt='%Y-%m-%d %H:%M:%S',
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            _FILE_HANDLER = handler
            logger.info(
                '=== Radio Player logging enabled | Python %s | %s | frozen=%s | base=%s ===',
                platform.python_version(),
                platform.platform(),
                getattr(sys, 'frozen', False),
                get_base_dir(),
            )
        except Exception:
            pass


def setup_logging(enabled=False):
    global _CONFIGURED
    logger = logging.getLogger('radio_player')
    if not _CONFIGURED:
        _CONFIGURED = True
        logger.setLevel(logging.INFO)
        logger.propagate = False
        logger.addHandler(logging.NullHandler())

        orig_excepthook = sys.excepthook

        def _handle_exception(exc_type, exc_value, exc_tb):
            if issubclass(exc_type, KeyboardInterrupt):
                orig_excepthook(exc_type, exc_value, exc_tb)
                return
            if _ENABLED:
                try:
                    logger.critical('Unhandled exception', exc_info=(exc_type, exc_value, exc_tb))
                except Exception:
                    pass
            orig_excepthook(exc_type, exc_value, exc_tb)

        sys.excepthook = _handle_exception

        if hasattr(threading, 'excepthook'):
            orig_thread_hook = threading.excepthook

            def _handle_thread_exception(args):
                if _ENABLED:
                    try:
                        logger.error(
                            'Unhandled thread exception in %s',
                            getattr(args.thread, 'name', 'unknown'),
                            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                        )
                    except Exception:
                        pass
                orig_thread_hook(args)

            threading.excepthook = _handle_thread_exception

    set_logging_enabled(enabled)
    return logger


def get_logger(name='radio_player'):
    return logging.getLogger(name)
