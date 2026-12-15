"""Run a coroutine in the background without losing it or its errors."""
import asyncio
import logging

_running = set()  # asyncio keeps only a weak reference to a task, so a task with no other holder can vanish


def _finished(task):
    _running.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logging.error(f"Background task {task.get_name()} failed: {error!r}", exc_info=error)


def spawn(coroutine, name=None, loop=None):
    """Start ``coroutine`` as a task. The task is kept until it ends, and an exception it raises is logged.

    ``loop`` defaults to the running loop. Returns the task, so a caller that wants to cancel it can.
    """
    loop = loop or asyncio.get_running_loop()
    task = loop.create_task(coroutine, name=name) if name else loop.create_task(coroutine)
    if hasattr(task, "add_done_callback"):  # A stand-in loop in a test may hand back something else.
        _running.add(task)
        task.add_done_callback(_finished)
    return task
