"""Draft reasoning interface (v0alpha1): tahi's reasoner behind engine-neutral messages.

Not a standard. Needs the ``interface`` extra: ``pip install -e ".[interface]"``.
The messages are in ``proto/ori/v0alpha1/reasoning.proto``; ``reasoning_pb2.py`` is generated:

    python -m grpc_tools.protoc -Iproto/ori/v0alpha1 --python_out=src/tahi/interface \
        --pyi_out=src/tahi/interface proto/ori/v0alpha1/reasoning.proto
"""
