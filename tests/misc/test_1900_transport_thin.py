# -----------------------------------------------------------------------------
# Copyright (c) 2026, Oracle and/or its affiliates.
#
# This software is dual-licensed to you under the Universal Permissive License
# (UPL) 1.0 as shown at https://oss.oracle.com/licenses/upl and Apache License
# 2.0 as shown at http://www.apache.org/licenses/LICENSE-2.0. You may choose
# either license.
#
# If you elect to accept the software under the Apache License, Version 2.0,
# the following applies:
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# -----------------------------------------------------------------------------

"""
Module for testing the synchronous Thin transport without a database.
"""

import socket

import oracledb
import pytest


class ShortWritingSocket:
    """Limit individual sends while preserving the real socket's sendall."""

    def __init__(self, sock):
        self.sock = sock

    def __getattr__(self, name):
        return getattr(self.sock, name)

    def send(self, data):
        return self.sock.send(data[:8])


def test_misc_1900(monkeypatch, pytestconfig):
    "1900 - a short socket write does not truncate a Thin connect packet"
    if (
        pytestconfig.getoption("--use-thick-mode")
        or not oracledb.is_thin_mode()
    ):
        pytest.skip("requires thin mode")

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        host, port = listener.getsockname()
        with socket.create_connection((host, port), timeout=5) as client:
            peer, _ = listener.accept()
            with peer:
                # The listener sends no response. EOF ends the connect attempt
                # after the driver writes its first packet.
                peer.settimeout(5)
                peer.shutdown(socket.SHUT_WR)
                monkeypatch.setattr(
                    socket,
                    "create_connection",
                    lambda *args: ShortWritingSocket(client),
                )
                with pytest.raises(oracledb.DatabaseError, match="DPY-6005"):
                    oracledb.connect(
                        user="test", password="test", dsn=f"{host}:{port}/test"
                    )
                packet = b"".join(iter(lambda: peer.recv(4096), b""))

    # Before negotiation, each TNS packet declares its length in two bytes.
    offset = 0
    while offset < len(packet):
        length = int.from_bytes(packet[offset : offset + 2], "big")
        assert length >= 8
        offset += length
        assert offset <= len(packet)
    assert b"(SERVICE_NAME=test)" in packet
