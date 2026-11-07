"""The live stream: sending stock events to Kafka on Aiven, and reading them back (T13, T14).

uv run python -m shrink.streaming.produce   # send the next live events
uv run python -m shrink.streaming.peek      # show what is in the topic
"""
