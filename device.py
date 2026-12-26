from pathlib import Path
def address():
    return Path(__file__).with_name('device.txt').read_text().strip()
