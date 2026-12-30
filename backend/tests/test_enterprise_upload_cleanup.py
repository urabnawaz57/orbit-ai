import os
import tempfile
import uuid

from backend.api.ai_trade_integration import _cleanup_temp_paths


def test_analysis_cleanup_removes_all_request_uploads_from_temp_directory():
    paths = {}
    for name in ("invoice", "packing_list", "bill_of_lading"):
        path = os.path.join(
            tempfile.gettempdir(), "orbit-upload-%s-%s.pdf" % (uuid.uuid4().hex, name)
        )
        with open(path, "wb") as temp_file:
            temp_file.write(b"test upload")
        paths[name] = path

    _cleanup_temp_paths(paths)

    assert all(not os.path.exists(path) for path in paths.values())
