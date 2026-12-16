import asyncio

from iow.bus import EventBus


async def test_every_subscriber_gets_its_own_copy():
    bus = EventBus()
    dashboard = bus.subscribe()
    p3 = bus.subscribe()

    bus.publish({"id": "crash-1"})

    assert (await dashboard.get())["id"] == "crash-1"
    assert (await p3.get())["id"] == "crash-1"


async def test_history_keeps_only_the_last_n_events():
    bus = EventBus(history_size=3)
    for i in range(5):
        bus.publish({"id": i})

    assert [e["id"] for e in bus.history()] == [2, 3, 4]


async def test_a_late_subscriber_can_read_history_first():
    bus = EventBus()
    bus.publish({"id": "old"})
    inbox = bus.subscribe()
    bus.publish({"id": "new"})

    assert [e["id"] for e in bus.history()] == ["old", "new"]
    assert (await inbox.get())["id"] == "new"


async def test_a_slow_subscriber_never_blocks_the_others():
    bus = EventBus(queue_size=2)
    slow = bus.subscribe()  # never reads
    fast = bus.subscribe()

    for i in range(5):
        bus.publish({"id": i})
        assert (await asyncio.wait_for(fast.get(), 0.1))["id"] == i

    # the slow inbox kept the newest events, oldest were dropped
    assert [slow.get_nowait()["id"], slow.get_nowait()["id"]] == [3, 4]


async def test_unsubscribe_stops_delivery():
    bus = EventBus()
    inbox = bus.subscribe()
    bus.unsubscribe(inbox)
    bus.publish({"id": "x"})

    assert inbox.empty()
