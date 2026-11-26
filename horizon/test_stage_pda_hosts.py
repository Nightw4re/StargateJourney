from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from uuid import UUID
import zlib

import nbtlib as n

import stage_pda_hosts as hosts


class SavedHosts(unittest.TestCase):
    def test_owner_priority_nested_passengers_and_carrier_filter(self):
        attachment,field,kinds=hosts.bindings()
        self.assertEqual(kinds,["minecraft:player","minecraft:villager","sgjourney:human"])
        def entity(kind,ident,present=True):
            return n.Compound({"id":n.String(kind),"UUID":n.IntArray([0,0,0,ident]),
                "neoforge:attachments":n.Compound({attachment:n.Compound({field:n.Byte(int(present))})})})
        with tempfile.TemporaryDirectory() as tmp:
            world=Path(tmp)
            (world/"playerdata").mkdir()
            for i in (1,2):
                n.File(entity("minecraft:player",i)).save(world/"playerdata"/(str(UUID(int=i))+".dat"),gzipped=True)
            n.File({"Data":n.Compound({"Player":entity("minecraft:player",1,False)})}).save(world/"level.dat",gzipped=True)
            boat=entity("minecraft:boat",3)
            boat["Passengers"]=n.List[n.Compound]([entity("minecraft:villager",4),entity("sgjourney:human",5)])
            region=world/"dimensions/sgjourney/abydos/entities"
            region.mkdir(parents=True)
            chunk=BytesIO()
            n.File({"Entities":n.List[n.Compound]([boat])}).write(chunk)
            payload=zlib.compress(chunk.getvalue())
            data=b"\x00\x00\x02\x01"+bytes(8188)+(len(payload)+1).to_bytes(4,"big")+b"\x02"+payload
            (region/"r.0.0.mca").write_bytes(data)
            self.assertEqual(hosts.import_readings(world,(attachment,field,kinds)),[
                ("minecraft:player",UUID(int=2).hex),
                ("minecraft:villager",UUID(int=4).hex),
                ("sgjourney:human",UUID(int=5).hex),
            ])

    def test_unsupported_anvil_encoding_reports_affected_chunk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"r.-1.2.mca"
            path.write_bytes(b"\x00\x00\x02\x01"+bytes(8188)+b"\x00\x00\x00\x01\x04")
            with self.assertRaisesRegex(ValueError,"compression 4"):
                list(hosts.entities(path))

