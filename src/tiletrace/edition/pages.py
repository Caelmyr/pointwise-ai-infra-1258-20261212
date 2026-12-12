"""Annotation manifest pages preserve absolute frame positions on a short tail."""
from dataclasses import dataclass

from tiletrace.wire import digest, fields, integer, sequence


@dataclass(frozen=True, slots=True)
class Page:
    index: int
    start: int
    lanes: tuple[int, ...]

    @property
    def stop(self):
        return self.start + len(self.lanes)

    def labels(self):
        return [{"frame": frame, "lane": lane}
                for frame, lane in enumerate(self.lanes, self.start)]

    def content(self):
        return {"page": self.index, "start": self.start, "stop": self.stop,
                "labels": self.labels()}

    def to_record(self):
        content = self.content()
        return {"digest": digest(content), **content}


def paginate(lanes, width):
    return tuple(Page(index, start, tuple(lanes[start:start + width]))
                 for index, start in enumerate(range(0, len(lanes), width)))


def page_at(record, index):
    pages = record["pages"]
    integer(index, "page", 0, len(pages) - 1)
    return pages[index]


def normalized_labels(value):
    sequence(value, "submitted labels", 1, 4096)
    result = []
    for item in value:
        fields(item, ("frame", "lane"))
        result.append({"frame": integer(item["frame"], "frame", 0, 4095),
                       "lane": integer(item["lane"], "lane", 0, 63)})
    return result


def check_page(record, expected_index, expected_start):
    fields(record, ("digest", "page", "start", "stop", "labels"))
    labels = normalized_labels(record["labels"])
    if record["page"] != expected_index or record["start"] != expected_start:
        raise ValueError("page index or start differs from manifest order")
    stop = expected_start + len(labels)
    if record["stop"] != stop or [item["frame"] for item in labels] != list(range(expected_start, stop)):
        raise ValueError("page contains skipped or duplicated frames")
    body = {key: val for key, val in record.items() if key != "digest"}
    if digest(body) != record["digest"]:
        raise ValueError("page checksum disagrees with labels")
    return [label["lane"] for label in labels], stop


def export_slice(record, start, stop):
    """Read archived draft labels by absolute interval without changing console progress."""
    integer(start, "start", 0, len(record["lanes"]) - 1)
    integer(stop, "stop", start + 1, len(record["lanes"]))
    pages = []
    for page in record["pages"]:
        if page["stop"] <= start or stop <= page["start"]:
            continue
        labels = [row for row in page["labels"] if start <= row["frame"] < stop]
        pages.append({"page": page["page"], "page_digest": page["digest"], "labels": labels})
    if sum(len(page["labels"]) for page in pages) != stop - start:
        raise ValueError("export range is not covered by the manifest")
    return {"manifest": record["digest"], "start": start, "stop": stop, "pages": pages}


def layout(record, page_size, frame_count):
    """Verify the configured page width, including the last short page."""
    expected_starts = list(range(0, frame_count, page_size))
    if len(record["pages"]) != len(expected_starts):
        raise ValueError("page count differs from configured layout")
    for index, start in enumerate(expected_starts):
        page = record["pages"][index]
        stop = min(frame_count, start + page_size)
        if (page["page"], page["start"], page["stop"]) != (index, start, stop):
            raise ValueError("page boundaries differ from configured layout")
    return {"page_size": page_size, "tail_width": frame_count - expected_starts[-1]}
