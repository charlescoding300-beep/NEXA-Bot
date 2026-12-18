def host_ram():
    """(percent used, total GB) of the whole machine, read straight from /proc/meminfo.
    Returns (None, None) where that file doesn't exist (not Linux/Android)."""
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
        total, avail = info["MemTotal"], info.get("MemAvailable", info.get("MemFree", 0))
        return round(100 * (1 - avail / total), 1), total / 1048576
    except Exception:
        return None, None
