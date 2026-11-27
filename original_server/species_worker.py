"""Standalone species consumer; launched and stopped by the server lifecycle."""
import argparse
import asyncio
import logging
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline_common import Store, worker
from original_server.species_classifier import SpeciesClassifier
from original_server.species_jobs import classify_job


async def main(database, metadata_dir):
    # This process never loads MegaDetector or starts the HTTP server.
    # Torch thread limits apply here only, leaving detection resources unchanged.
    import torch
    torch.set_num_threads(max(1, int(os.getenv('SPECIESNET_CPU_THREADS', '1'))))
    torch.set_num_interop_threads(1)
    classifier = SpeciesClassifier.from_env()
    store = Store(database)

    async def handle(payload):
        await classify_job(metadata_dir, payload, classifier)

    await worker(store, 'species', handle)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--metadata-dir', required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [species-worker] %(levelname)s %(message)s')
    asyncio.run(main(args.database, args.metadata_dir))
