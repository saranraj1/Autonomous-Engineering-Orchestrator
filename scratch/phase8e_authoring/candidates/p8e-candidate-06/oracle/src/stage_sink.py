"""Stage 3: Output batch sink with quarantine tap."""
class StreamSink:
    def __init__(self, quarantine_mgr):
        self.quarantine_mgr = quarantine_mgr
        self.committed = []

    def process_stream(self, raw_records: list[dict], parser_fn, transform_fn):
        for raw in raw_records:
            try:
                rec = parser_fn(raw)
            except Exception as e:
                self.quarantine_mgr.quarantine(raw, "parser", str(e))
                continue

            try:
                rec = transform_fn(rec)
                self.committed.append(rec)
            except Exception as e:
                self.quarantine_mgr.quarantine(raw, "transform", str(e))
