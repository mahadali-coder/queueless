import configparser


def load(path="settings.ini"):
    """The client section of the settings file."""
    config = configparser.ConfigParser()
    config.read(path)
    return config["client"]


def timeout(path="settings.ini"):
    """How long the client waits, in seconds."""
    return load(path).getint("timeout")
