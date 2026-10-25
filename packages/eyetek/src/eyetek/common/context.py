import multiprocessing as mp


# Eyetek always starts its worker processes with the "spawn" method, whatever
# the host application's default start method is. Forking can leave child
# processes hanging upon join, and it is unsafe once threads (or PyTorch) are
# running. Events and queues shared with workers must come from this context
# too (or from a multiprocessing manager).
mp_context = mp.get_context("spawn")
