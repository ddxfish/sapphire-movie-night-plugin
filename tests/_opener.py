"""What a device's driver gives for another program to open its file with:
a module that needs nothing of Sapphire's. Here: a file of this disk."""


def open_file(path, password=''):
    return open(path, 'rb')
