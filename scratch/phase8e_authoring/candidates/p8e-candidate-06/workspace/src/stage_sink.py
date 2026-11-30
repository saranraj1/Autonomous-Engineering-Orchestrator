"""Stage 3: Output batch sink."""
class StreamSink:
    def __init__(self, quarantine_mgr):
        self.quarantine_mgr = quarantine_mgr
        self.committed = []

    def process_stream(self, raw_records: list[dict], parser_fn, transform_fn):
        # Bug: halts entire stream on any exception instead of routing to quarantine
        for raw in raw_records:
            rec = parser_fn(raw)
            rec = transform_fn(rec)
            self.committed.append(rec)
