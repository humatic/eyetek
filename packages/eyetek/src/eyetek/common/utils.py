
def keep_running(stop_event):
    """
    Check the given stop event (threading or multiprocessing event) and return
    False if it has been triggered. The event can be None, in which case
    always return True.
    """
    if stop_event and stop_event.is_set():
        return False
    return True
