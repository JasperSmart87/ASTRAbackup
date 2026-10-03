import os
import threading
import time

import httpx
import psutil
import pytest

from chroma_runtime import ChromaRuntime


def test_server_preserves_records_across_restart(tmp_path):
    runtime=ChromaRuntime(tmp_path)
    try:
        collection=runtime.client.get_or_create_collection('continuity',embedding_function=None)
        collection.add(ids=['one'],embeddings=[[1.,0.,0.]],metadatas=[{'stage':'initial'}])
        collection.update(ids=['one'],metadatas=[{'stage':'updated'}])
        assert collection.get(ids=['one'])['metadatas']==[{'stage':'updated'}]
    finally:
        runtime.close()
    assert runtime.process.poll() is not None
    restored=ChromaRuntime(tmp_path)
    try:
        assert restored.client.get_collection('continuity',embedding_function=None).get(ids=['one'])['metadatas']==[{'stage':'updated'}]
    finally:
        restored.close()


def test_local_embedder_can_write_and_query_text_through_http(tmp_path):
    from chroma_runtime import ChromaEmbeddingAdapter
    from embedder import LocalEmbedder
    embedder=LocalEmbedder()
    embedder._mode='hash'
    runtime=ChromaRuntime(tmp_path)
    try:
        collection=runtime.client.get_or_create_collection('embedded',embedding_function=ChromaEmbeddingAdapter(embedder))
        collection.add(ids=['one','two'],documents=['A remembered blue cube.','A red sphere.'])
        result=collection.query(query_texts=['A remembered blue cube.'],n_results=1)
        assert result['ids']==[['one']]
        assert result['documents']==[['A remembered blue cube.']]
    finally:
        runtime.close()


@pytest.mark.skipif(os.name!='nt',reason='Windows service process suspension test')
def test_stalled_service_times_out_without_stopping_parent_threads(tmp_path):
    runtime=ChromaRuntime(tmp_path,request_timeout=.5)
    paused=[]
    beats=[]
    stop=threading.Event()
    def pulse():
        while not stop.wait(.01):
            beats.append(time.monotonic())
    worker=threading.Thread(target=pulse,daemon=True)
    worker.start()
    try:
        collection=runtime.client.get_or_create_collection('availability',embedding_function=None)
        processes=psutil.Process(runtime.process.pid).children(recursive=True)+[psutil.Process(runtime.process.pid)]
        for process in processes:
            process.suspend()
            paused.append(process)
        start=time.monotonic()
        with pytest.raises(httpx.TimeoutException):
            collection.count()
        assert time.monotonic()-start < 3
        assert len(beats)>=5
    finally:
        for process in reversed(paused):
            if process.is_running():
                process.resume()
        stop.set()
        worker.join(timeout=1)
        runtime.close()
