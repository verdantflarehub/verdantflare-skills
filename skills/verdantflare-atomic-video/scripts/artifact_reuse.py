"""Source checkout bridge. Standalone builds copy the shared module directly."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

_spec = spec_from_file_location("vf_shared_media", Path(__file__).resolve().parents[2] / "_shared/artifact_reuse.py")
_shared = module_from_spec(_spec)
_spec.loader.exec_module(_shared)
resolve = _shared.resolve
receipt = _shared.receipt
save_receipt = _shared.save_receipt
download_pair = _shared.download_pair
read_sidecar = _shared.read_sidecar
import_write_id = _shared.import_write_id
download = _shared.download
UUID7 = _shared.UUID7
