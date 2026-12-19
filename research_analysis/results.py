"""Notebook outputs held in memory until the caller chooses to publish."""
from dataclasses import dataclass, field


@dataclass
class Results:
    tables: dict = field(default_factory=dict)
    messages: list = field(default_factory=list)

    def table(self, data, name, **options):
        self.tables[name] = (data.copy(), options)

    def log(self, *parts, **options):
        self.messages.append(("text", parts, options))

    def show(self, data):
        self.messages.append(("display", (data,), {}))

    def publish(self, writer, display):
        for name, (data, options) in self.tables.items():
            writer(data, name, **options)
        for kind, args, options in self.messages:
            (display if kind == "display" else print)(*args, **options)
