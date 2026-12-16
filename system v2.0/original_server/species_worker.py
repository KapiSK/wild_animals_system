"""Standalone species consumer; launched and stopped by the server lifecycle."""
import argparse
import asyncio
import logging
import os
from pathlib import Path
import sys

# Shared modules live at the repository root, above system v2.0/.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
# Resolve original_server.* from this version, ahead of any legacy copy.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline_common import Store, worker
from original_server.species_classifier import SpeciesClassifier
from original_server.species_jobs import consume_species
from original_server.legacy_detector import LegacyDetector


async def main(database, metadata_dir):
    # Legacy MD is loaded only on demand in this isolated CPU process.
    # Torch thread limits apply here only, leaving detection resources unchanged.
    import torch
    torch.set_num_threads(max(1, int(os.getenv('SPECIESNET_CPU_THREADS', '1'))))
    torch.set_num_interop_threads(1)
    classifier = SpeciesClassifier.from_env()
    store = Store(database)
    legacy_detector = LegacyDetector()

    async def handle(payload):
        await consume_species(store, metadata_dir, payload, classifier, legacy_detector)

    await worker(store, 'species', handle, idle_timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--metadata-dir', required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [species-worker] %(levelname)s %(message)s')
    asyncio.run(main(args.database, args.metadata_dir))
