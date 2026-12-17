"""Offline EC2 contract tests. No AWS client or credentials are used."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import botocore.session
from botocore.validate import validate_parameters

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lab

MODEL = botocore.session.get_session().get_service_model("ec2")
RUN = "b31-" + "a" * 16
IP = "1.1.1.1"  # fixture, never used for network traffic


class OfflineEC2:
    """Validate SDK request types and explicitly simulate only this topology."""

    def __init__(self):
        self.data = {}
        self.calls = []

    def get_waiter(self, name):
        return Mock()

    def __getattr__(self, name):
        def call(**kwargs):
            op = "".join(part.capitalize() for part in name.split("_"))
            validate_parameters(kwargs, MODEL.operation_model(op).input_shape)
            self.calls.append((op, kwargs))
            if op == "DescribeInstanceTypes":
                return {"InstanceTypes": [{"FreeTierEligible": True}]}
            if op == "DescribeImages":
                return {
                    "Images": [
                        {"ImageId": "ami-1", "CreationDate": "2026", "RootDeviceName": "/dev/xvda"}
                    ]
                }
            if name.startswith("describe_"):
                kind, field = next((k, c[1]) for k, c in lab.KINDS.items() if c[0] == name)
                rows = [self.data[kind]] if kind in self.data else []
                return {field: [{"Instances": rows}] if kind == "instance" else rows}
            if op == "AssociateRouteTable":
                return {"AssociationId": "assoc"}
            if op == "TerminateInstances":
                self.data["instance"]["State"]["Name"] = "terminated"
                self.data.pop("volume")
                self.data.pop("eni")
            if name.startswith("delete_"):
                self.data.pop(next(k for k, c in lab.KINDS.items() if c[2] in kwargs))
            if "TagSpecifications" not in kwargs:
                return {}
            for spec in kwargs["TagSpecifications"]:
                kind = {
                    "key-pair": "key",
                    "internet-gateway": "igw",
                    "route-table": "rt",
                    "network-interface": "eni",
                    "security-group": "sg",
                }.get(spec["ResourceType"], spec["ResourceType"])
                self.data[kind] = {lab.KINDS[kind][2]: kind + "-1", "Tags": spec["Tags"]}
            return {
                "ImportKeyPair": self.data.get("key"),
                "CreateVpc": {"Vpc": self.data.get("vpc")},
                "CreateSubnet": {"Subnet": self.data.get("subnet")},
                "CreateInternetGateway": {"InternetGateway": self.data.get("igw")},
                "CreateRouteTable": {"RouteTable": self.data.get("rt")},
                "CreateSecurityGroup": self.data.get("sg"),
                "RunInstances": {"Instances": [self.data.get("instance")]},
            }[op]

        return call


class LabTests(unittest.TestCase):
    def setUp(self):
        self.s = {"run": RUN, "ip": IP, "phase": "started"}
        self.ec = OfflineEC2()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        lab.LOCAL.mkdir(exist_ok=True)
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=lab.LOCAL)))
        self.stack.enter_context(patch.multiple(lab, LOCAL=folder, STATE=folder / "state.json"))
        self.stack.enter_context(patch("time.sleep"))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def launch(self):
        lab.launch(self.ec, self.s)
        d = self.ec.data
        for k in ("instance", "sg", "subnet", "rt", "eni"):
            d[k]["VpcId"] = "vpc-1"
        d["instance"].update(
            State={"Name": "running"},
            PublicIpAddress=IP,
            SubnetId="subnet-1",
            SecurityGroups=[{"GroupId": "sg-1"}],
            RootDeviceName="/dev/xvda",
            BlockDeviceMappings=[{
                "DeviceName": "/dev/xvda",
                "Ebs": {"VolumeId": "volume-1", "DeleteOnTermination": True},
            }],
            NetworkInterfaces=[{
                "NetworkInterfaceId": "eni-1",
                "Attachment": {"DeviceIndex": 0, "DeleteOnTermination": True},
            }],
        )
        d["eni"].update(Attachment={"InstanceId": "instance-1"})
        d["volume"].update(Size=8, Encrypted=True)
        d["vpc"].update(CidrBlock="10.0.0.0/16")
        d["subnet"].update(CidrBlock="10.0.1.0/24")
        d["rt"].update(
            Associations=[
                {"SubnetId": "subnet-1", "Main": False, "RouteTableAssociationId": "assoc"}
            ],
            Routes=[{"GatewayId": "igw-1", "State": "active", "DestinationCidrBlock": lab.ALL}],
        )
        d["igw"].update(Attachments=[{"VpcId": "vpc-1", "State": "available"}])
        calls = dict(self.ec.calls)
        d["sg"].update(
            IpPermissions=calls["AuthorizeSecurityGroupIngress"]["IpPermissions"],
            IpPermissionsEgress=calls["AuthorizeSecurityGroupEgress"]["IpPermissions"],
        )
        return d

    def test_deploy_verify_cleanup_and_policy(self):
        d = self.launch()
        config = dict(self.ec.calls)["RunInstances"]
        self.assertEqual(
            (config["MinCount"], config["MaxCount"], config["InstanceType"]), (1, 1, "t3.micro")
        )
        self.assertEqual(config["CreditSpecification"]["CpuCredits"], "standard")
        self.assertEqual(config["MetadataOptions"]["HttpTokens"], "required")
        self.assertTrue(config["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        self.assertTrue(config["BlockDeviceMappings"][0]["Ebs"]["DeleteOnTermination"])
        self.assertEqual(lab.network(self.s, lab.inventory(self.ec, self.s)), IP)
        lab.cleanup(self.ec, self.s)
        self.assertEqual(set(d), {"instance"})
        self.assertEqual(self.s["phase"], "cleaned")
        lab.cleanup(self.ec, self.s)
        actions = [op for op, _ in self.ec.calls]
        self.assertEqual(actions.count("TerminateInstances"), 1)
        self.assertLess(actions.index("DetachInternetGateway"), actions.index("DeleteVpc"))
        policy = lab.policy("0" * 12, RUN)
        self.assertLess(len(json.dumps(policy, separators=(",", ":"))), 6144)
        allowed = set()
        for row in policy["Statement"]:
            self.assertEqual(
                row["Condition"]["StringEquals"]["aws:RequestedRegion"], "ap-northeast-2"
            )
            for a in row["Action"]:
                self.assertTrue(a.startswith("ec2:") and "*" not in a)
                if row["Resource"] == ["*"]:
                    self.assertTrue(a.startswith("ec2:Describe"))
                allowed.add(a[4:])
        self.assertEqual(allowed, set(actions) | {"GetConsoleOutput", "CreateTags"})

    def test_wrong_account_or_run_denied(self):
        self.s["account"] = "0" * 12
        lab.save(self.s)
        for account, confirm in (("1" * 12, RUN), ("0" * 12, "wrong")):
            with (
                patch.object(lab, "auth", return_value=(Mock(), account)),
                patch.object(sys, "argv", ["lab.py", "cleanup", "--confirm", confirm]),
                patch.object(lab, "cleanup") as clean,
                self.assertRaises(ValueError),
            ):
                lab.main()
            clean.assert_not_called()

    def test_mismatched_tags(self):
        d = self.launch()
        d["instance"]["Tags"] = [{"Key": "Lab", "Value": "foreign"}]
        with self.assertRaises(ValueError):
            lab.cleanup(self.ec, self.s)
        self.assertNotIn("TerminateInstances", dict(self.ec.calls))

    def test_open_ssh_and_blackhole_rejected(self):
        d = self.launch()
        lab.inventory(self.ec, self.s)
        d["sg"]["IpPermissions"][1] = lab.rules(22)
        with self.assertRaises(ValueError):
            lab.network(self.s, d)
        d["sg"]["IpPermissions"][1] = lab.rules(22, IP + "/32")
        d["rt"]["Routes"][0]["State"] = "blackhole"
        with self.assertRaises(ValueError):
            lab.network(self.s, d)

    def test_partial_cleanup_and_lost_response(self):
        self.ec.data["vpc"] = {"VpcId": "vpc-1", "Tags": [{"Key": "Lab", "Value": RUN}]}
        lab.cleanup(self.ec, self.s)
        self.assertEqual(self.s["vpc"], "vpc-1")
        self.assertEqual(self.ec.data, {})

    def test_residual_volume_never_marked_clean(self):
        self.ec.data["volume"] = {"VolumeId": "volume-1", "Tags": [{"Key": "Lab", "Value": RUN}]}
        with self.assertRaises(ValueError):
            lab.cleanup(self.ec, self.s)
        self.assertNotEqual(self.s["phase"], "cleaned")

    def test_ssh_and_exact_external_response(self):
        self.launch()
        self.ec.get_console_output = Mock(return_value={"Output": "SHA256:fixture"})
        with (
            patch(
                "lab.subprocess.check_output",
                side_effect=[
                    b"scan",
                    b"256 SHA256:fixture key",
                    "localhost 200",
                    b"scan",
                    b"256 SHA256:fixture key",
                    "localhost 200",
                ],
            ) as ssh,
            patch("lab.http.client.HTTPConnection") as http,
        ):
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"OK\n"
            lab.verify(self.ec, self.s)
            http.return_value.request.assert_called_once_with("GET", "/health")
            subprocess.run(["bash", "-n"], input=ssh.call_args.args[0][-1], text=True, check=True)
            response.read.return_value = b"not OK"
            with self.assertRaises(ValueError):
                lab.verify(self.ec, self.s)

    def test_unknown_disk_and_id_mismatch(self):
        d = self.launch()
        d["instance"]["BlockDeviceMappings"][0]["Ebs"]["VolumeId"] = "vol-foreign"
        with self.assertRaises(ValueError):
            lab.cleanup(self.ec, self.s)
        self.s["instance"] = "i-other"
        with self.assertRaises(ValueError):
            lab.cleanup(self.ec, self.s)
        self.assertNotIn("TerminateInstances", dict(self.ec.calls))

    def test_unexpected_network_attachment_blocks_termination(self):
        d = self.launch()
        interfaces = d["instance"]["NetworkInterfaces"]
        interfaces.append({"NetworkInterfaceId": "eni-other",
                           "Attachment": {"DeviceIndex": 1, "DeleteOnTermination": True}})
        with self.assertRaisesRegex(ValueError, "ENI"):
            lab.cleanup(self.ec, self.s)
        interfaces.pop()
        interfaces[0]["Attachment"]["DeleteOnTermination"] = False
        with self.assertRaisesRegex(ValueError, "ENI"):
            lab.cleanup(self.ec, self.s)
        interfaces[0]["Attachment"]["DeleteOnTermination"] = True
        d["eni"]["Attachment"]["InstanceId"] = "instance-other"
        with self.assertRaisesRegex(ValueError, "ENI"):
            lab.cleanup(self.ec, self.s)
        self.assertNotIn("TerminateInstances", dict(self.ec.calls))

    def test_missing_root_disk_blocks_termination(self):
        d = self.launch()
        d["instance"]["BlockDeviceMappings"] = []
        with self.assertRaisesRegex(ValueError, "루트 디스크"):
            lab.cleanup(self.ec, self.s)
        self.assertNotIn("TerminateInstances", dict(self.ec.calls))

    def test_already_terminating_is_waited_for(self):
        d = self.launch()
        d["instance"]["State"]["Name"] = "shutting-down"
        waiter = Mock()
        def finish(**kwargs):
            d["instance"]["State"]["Name"] = "terminated"
            d.pop("volume")
            d.pop("eni")
        waiter.wait.side_effect = finish
        self.ec.get_waiter = Mock(return_value=waiter)
        lab.cleanup(self.ec, self.s)
        waiter.wait.assert_called_once_with(InstanceIds=["instance-1"])
        self.assertNotIn("TerminateInstances", dict(self.ec.calls))
        self.assertEqual(self.s["phase"], "cleaned")

    def test_partial_host_fingerprint_denied_before_ssh(self):
        self.launch()
        self.ec.get_console_output = Mock(return_value={"Output": "256 SHA256:fixtureXYZ host"})
        with patch("lab.subprocess.check_output",
                   side_effect=[b"scan", b"256 SHA256:fixture key"]) as calls:
            with self.assertRaisesRegex(ValueError, "지문"):
                lab.verify(self.ec, self.s)
            self.assertEqual(calls.call_count, 2)

    def test_duplicate_tagged_resources(self):
        self.ec.describe_instances = Mock(return_value={"Reservations": [{"Instances": [{}, {}]}]})
        with self.assertRaises(ValueError):
            lab.cleanup(self.ec, self.s)

    def test_bad_ssh_input(self):
        for addr in ("0.0.0.0/0", "10.0.0.1", "127.0.0.1", "::1", "224.0.0.1", "x"):
            with self.assertRaises(ValueError):
                lab.public(addr)

    def test_cloud_init_syntax(self):
        script = lab.user_data()
        self.assertLess(len(script.encode()), 16384)
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
        self.assertIn("location = /health", script)
        self.assertIn("80}:8080", script)


if __name__ == "__main__":
    unittest.main()
