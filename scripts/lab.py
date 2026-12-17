"""B3-1. No mutating AWS calls without a matching explicit run ID."""

import argparse
import datetime
import fcntl
import http.client
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from policy import OWNER, REGION, policy

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
STATE = LOCAL / "state.json"
ALL = "0.0.0.0/0"
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
os.environ["AWS_IGNORE_CONFIGURED_ENDPOINT_URLS"] = "true"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def public(ip):
    addr = ipaddress.IPv4Address(ip)
    require(
        addr.is_global and not addr.is_multicast and not addr.is_reserved,
        "단일 공인 IPv4를 입력하세요. CIDR 입력 금지",
    )
    return str(addr)


def save(s):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2) + "\n")
    tmp.replace(STATE)


def record(s, message):
    line = datetime.datetime.now(datetime.UTC).isoformat() + " " + message
    print(line, flush=True)
    with (LOCAL / (s["run"] + ".log")).open("a") as log:
        print(line, file=log)


def auth():
    session = boto3.Session(region_name=REGION)
    require(session.get_credentials() is not None, "AWS 자격 증명 없음")
    caller = session.client("sts").get_caller_identity()
    require(
        re.fullmatch(r"arn:aws:(iam::\d{12}:user|sts::\d{12}:assumed-role)/.+", caller["Arn"]),
        "IAM 사용자 또는 전용 Role만 허용",
    )
    print("서울 STS 인증 확인 (권한·잔여 크레딧 미검증)")
    return session, caller["Account"]


def user_data():
    conf = (ROOT / "web/nginx.conf").read_text()
    run = (ROOT / "web/run.sh").read_text()
    return f"""#!/bin/bash
set -euo pipefail
dnf install -y docker
systemctl enable --now docker
mkdir -p /opt/b31
cd /opt/b31
cat > nginx.conf <<'CONFIG'
{conf}CONFIG
chmod 644 nginx.conf
{run}
"""


def rules(port, cidr=ALL):
    return {"IpProtocol": "tcp", "FromPort": port, "ToPort": port, "IpRanges": [{"CidrIp": cidr}]}


def launch(ec, s):
    types = ec.describe_instance_types(InstanceTypes=["t3.micro"])["InstanceTypes"]
    require(types and types[0].get("FreeTierEligible"), "t3.micro 무료 대상 미확인")
    images = ec.describe_images(
        Owners=[OWNER],
        Filters=[
            {"Name": k, "Values": [v]}
            for k, v in (
                ("name", "al2023-ami-2023.*-kernel-*-x86_64"),
                ("state", "available"),
                ("free-tier-eligible", "true"),
                ("is-public", "true"),
                ("root-device-type", "ebs"),
            )
        ],
    )["Images"]
    require(images, "프리 티어 대상 Amazon Linux 2023 AMI 없음")
    ami = max(images, key=lambda x: x["CreationDate"])
    name = s["run"]
    ip = public(s["ip"])
    key = LOCAL / name
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)],
        check=True,
        stdin=subprocess.DEVNULL,
    )

    def tags(*kinds):
        return [
            {
                "ResourceType": k,
                "Tags": [{"Key": "Lab", "Value": name}, {"Key": "Name", "Value": name}],
            }
            for k in kinds
        ]

    def keep(kind, value):
        s[kind] = value
        save(s)
        record(s, f"{kind} {value}")
        return value

    keep("ami", ami["ImageId"])
    keep(
        "key",
        ec.import_key_pair(
            KeyName=name,
            PublicKeyMaterial=key.with_suffix(".pub").read_bytes(),
            TagSpecifications=tags("key-pair"),
        )["KeyPairId"],
    )
    vpc = keep(
        "vpc", ec.create_vpc(CidrBlock="10.0.0.0/16", TagSpecifications=tags("vpc"))["Vpc"]["VpcId"]
    )
    ec.get_waiter("vpc_available").wait(VpcIds=[vpc])
    subnet = keep(
        "subnet",
        ec.create_subnet(VpcId=vpc, CidrBlock="10.0.1.0/24", TagSpecifications=tags("subnet"))[
            "Subnet"
        ]["SubnetId"],
    )
    igw = keep(
        "igw",
        ec.create_internet_gateway(TagSpecifications=tags("internet-gateway"))["InternetGateway"][
            "InternetGatewayId"
        ],
    )
    ec.attach_internet_gateway(VpcId=vpc, InternetGatewayId=igw)
    rt = keep(
        "rt",
        ec.create_route_table(VpcId=vpc, TagSpecifications=tags("route-table"))["RouteTable"][
            "RouteTableId"
        ],
    )
    ec.create_route(RouteTableId=rt, GatewayId=igw, DestinationCidrBlock=ALL)
    keep("assoc", ec.associate_route_table(SubnetId=subnet, RouteTableId=rt)["AssociationId"])
    sg = keep(
        "sg",
        ec.create_security_group(
            VpcId=vpc,
            GroupName=name,
            Description="B3-1 web",
            TagSpecifications=tags("security-group"),
        )["GroupId"],
    )
    ec.revoke_security_group_egress(
        GroupId=sg, IpPermissions=[{"IpProtocol": "-1", "IpRanges": [{"CidrIp": ALL}]}]
    )
    ec.authorize_security_group_egress(GroupId=sg, IpPermissions=[rules(443)])
    ec.authorize_security_group_ingress(
        GroupId=sg, IpPermissions=[rules(80), rules(22, ip + "/32")]
    )
    instance = ec.run_instances(
        ImageId=ami["ImageId"],
        KeyName=name,
        ClientToken=name,
        MinCount=1,
        MaxCount=1,
        InstanceType="t3.micro",
        CreditSpecification={"CpuCredits": "standard"},
        MetadataOptions={"HttpTokens": "required", "HttpPutResponseHopLimit": 1},
        NetworkInterfaces=[
            {
                "DeviceIndex": 0,
                "SubnetId": subnet,
                "Groups": [sg],
                "AssociatePublicIpAddress": True,
                "DeleteOnTermination": True,
            }
        ],
        BlockDeviceMappings=[
            {
                "DeviceName": ami["RootDeviceName"],
                "Ebs": {
                    "VolumeType": "gp3",
                    "VolumeSize": 8,
                    "Encrypted": True,
                    "DeleteOnTermination": True,
                },
            }
        ],
        UserData=user_data(),
        TagSpecifications=tags("instance", "volume", "network-interface"),
    )["Instances"][0]
    iid = keep("instance", instance["InstanceId"])
    ec.get_waiter("instance_running").wait(InstanceIds=[iid])
    record(s, "running 상태 도달. 초기화 후 verify 실행")


# tag query also recovers a create whose API response was interrupted
KINDS = {
    "instance": ("describe_instances", "Reservations", "InstanceId"),
    "volume": ("describe_volumes", "Volumes", "VolumeId"),
    "eni": ("describe_network_interfaces", "NetworkInterfaces", "NetworkInterfaceId"),
    "eip": ("describe_addresses", "Addresses", "AllocationId"),
    "key": ("describe_key_pairs", "KeyPairs", "KeyPairId"),
    "sg": ("describe_security_groups", "SecurityGroups", "GroupId"),
    "rt": ("describe_route_tables", "RouteTables", "RouteTableId"),
    "subnet": ("describe_subnets", "Subnets", "SubnetId"),
    "igw": ("describe_internet_gateways", "InternetGateways", "InternetGatewayId"),
    "vpc": ("describe_vpcs", "Vpcs", "VpcId"),
}


def inventory(ec, s):
    found = {}
    for kind, (call, field, ident) in KINDS.items():
        page = getattr(ec, call)(Filters=[{"Name": "tag:Lab", "Values": [s["run"]]}])
        require(not page.get("NextToken"), "여러 페이지 발견. 수동 점검 필요")
        rows = page[field]
        if kind == "instance":
            rows = [i for r in rows for i in r["Instances"]]
        require(len(rows) <= 1, kind + " 중복. 수동 점검 필요")
        if rows:
            obj = rows[0]
            require(
                {t["Key"]: t["Value"] for t in obj["Tags"]}.get("Lab") == s["run"]
                and obj[ident] == s.get(kind, obj[ident]),
                kind + " 소유 확인 실패",
            )
            if kind not in s:
                s[kind] = obj[ident]
                save(s)
            found[kind] = obj
    if "eni" in found:
        require(
            not ec.describe_addresses(
                Filters=[{"Name": "network-interface-id", "Values": [s["eni"]]}]
            )["Addresses"],
            "연결된 EIP 발견. 소유자와 확인 필요",
        )
    summary = {k: s[k] for k in found}
    if "instance" in found:
        summary["status"] = found["instance"]["State"]["Name"]
        summary["publicIP"] = found["instance"].get("PublicIpAddress")
    record(s, "태그 조회 " + json.dumps(summary))
    return found


def permissions(entries):
    result = []
    for item in entries:
        require(
            item["IpProtocol"] == "tcp"
            and item["FromPort"] == item["ToPort"]
            and not any(item.get(k) for k in ("Ipv6Ranges", "PrefixListIds", "UserIdGroupPairs")),
            "예상 외 SG 규칙",
        )
        result.extend((item["FromPort"], r["CidrIp"]) for r in item["IpRanges"])
    return sorted(result)


def check_attachments(s, found):
    """Only the lab's root disk and primary network interface may be auto-deleted."""
    instance = found["instance"]
    disks = instance.get("BlockDeviceMappings", [])
    require(
        len(disks) == 1 and "volume" in found
        and disks[0].get("DeviceName") == instance.get("RootDeviceName")
        and disks[0].get("Ebs", {}).get("VolumeId") == s["volume"]
        and disks[0]["Ebs"].get("DeleteOnTermination") is True,
        "루트 디스크의 ID, 개수 또는 자동 삭제 설정 불일치. 수동 확인 필요",
    )
    interfaces = instance.get("NetworkInterfaces", [])
    require(
        len(interfaces) == 1 and "eni" in found
        and interfaces[0].get("NetworkInterfaceId") == s["eni"]
        and interfaces[0].get("Attachment", {}).get("DeviceIndex") == 0
        and interfaces[0]["Attachment"].get("DeleteOnTermination") is True
        and found["eni"].get("Attachment", {}).get("InstanceId") == s["instance"],
        "기본 ENI의 ID, 연결 대상, 개수 또는 자동 삭제 설정 불일치. 수동 확인 필요",
    )


def network(s, found):
    require(set(found) == set(KINDS) - {"eip"}, "리소스 수 또는 EIP 확인 필요")
    check_attachments(s, found)
    i, rt, sg = (found[k] for k in ("instance", "rt", "sg"))
    require(
        all(found[k]["VpcId"] == s["vpc"] for k in ("instance", "sg", "subnet", "rt", "eni"))
        and found["vpc"]["CidrBlock"] == "10.0.0.0/16"
        and found["subnet"]["CidrBlock"] == "10.0.1.0/24"
        and i["SubnetId"] == s["subnet"]
        and i["State"]["Name"] == "running"
        and [g["GroupId"] for g in i["SecurityGroups"]] == [s["sg"]],
        "VPC/EC2 확인 필요",
    )
    require(
        any(
            a["VpcId"] == s["vpc"] and a["State"] == "available"
            for a in found["igw"]["Attachments"]
        )
        and any(a.get("SubnetId") == s["subnet"] for a in rt["Associations"])
        and any(
            r.get("DestinationCidrBlock") == ALL
            and r.get("GatewayId") == s["igw"]
            and r["State"] == "active"
            for r in rt["Routes"]
        ),
        "라우팅 확인 필요",
    )
    require(
        permissions(sg["IpPermissions"]) == [(22, s["ip"] + "/32"), (80, ALL)]
        and permissions(sg["IpPermissionsEgress"]) == [(443, ALL)],
        "SG 범위 확인 필요",
    )
    require(
        found["volume"]["Encrypted"] and found["volume"]["Size"] == 8,
        "루트 볼륨 확인 필요",
    )
    return public(i.get("PublicIpAddress", ""))


def verify(ec, s):
    ip = network(s, inventory(ec, s))
    record(s, "VPC / IGW / 기본 경로 / SG / EBS 검사 통과")
    # Match the scanned SSH host key against trusted EC2 console output.
    output = ec.get_console_output(InstanceId=s["instance"], Latest=True).get("Output") or ""
    scan = subprocess.check_output(
        ["ssh-keyscan", "-T", "5", "-t", "ed25519", ip], stderr=subprocess.DEVNULL
    )
    fingerprint = (
        subprocess.check_output(["ssh-keygen", "-lf", "-", "-E", "sha256"], input=scan)
        .decode()
        .split()[1]
    )
    require(
        fingerprint.startswith("SHA256:") and fingerprint in output.split(),
        "콘솔 SSH 호스트 지문 불일치 또는 초기화 중. 접속 중단",
    )
    hosts = LOCAL / "known_hosts"
    hosts.write_bytes(scan)
    remote = """set -eu
sudo cloud-init status --wait
sudo docker ps --filter name=b31-web --format '{{.Names}} {{.Image}} {{.Status}} {{.Ports}}'
test "$(sudo docker inspect -f '{{.State.Running}}' b31-web)" = true
curl -fsS --max-time 8 -o /dev/null -w 'localhost %{http_code}\\n' http://localhost/ | grep -x 'localhost 200'
test "$(curl -fsS --max-time 8 http://localhost/health)" = OK
curl -fsS --max-time 10 -o /dev/null -w 'example.com %{http_code}\\n' https://example.com/ | grep -x 'example.com 200'
"""
    result = subprocess.check_output(
        [
            "ssh",
            "-F",
            "/dev/null",
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            f"UserKnownHostsFile={hosts}",
            "-i",
            str(LOCAL / s["run"]),
            "ec2-user@" + ip,
            remote,
        ],
        timeout=180,
        text=True,
    )
    record(s, result.strip())
    conn = http.client.HTTPConnection(ip, 80, timeout=8)
    try:
        conn.request("GET", "/health")
        rsp = conn.getresponse()
        body = rsp.read(64)
        require(rsp.status == 200 and body == b"OK\n", f"외부 검증 실패 HTTP {rsp.status}")
        record(s, f"GET http://{ip}/health → 200 OK / OK")
    finally:
        conn.close()


def gone(ec, s):
    """Double-check known IDs independently of Lab tag filters before reporting."""
    filters = {
        "instance": "instance-id",
        "volume": "volume-id",
        "eni": "network-interface-id",
        "key": "key-pair-id",
        "sg": "group-id",
        "rt": "route-table-id",
        "subnet": "subnet-id",
        "igw": "internet-gateway-id",
        "vpc": "vpc-id",
    }
    for kind, key in filters.items():
        if kind not in s:
            continue
        call, field, _ = KINDS[kind]
        rows = getattr(ec, call)(Filters=[{"Name": key, "Values": [s[kind]]}])[field]
        if kind == "instance":
            rows = [i for r in rows for i in r["Instances"] if i["State"]["Name"] != "terminated"]
        require(not rows, kind + " 기존 ID가 아직 남아 있음")


def cleanup(ec, s):
    found = inventory(ec, s)
    require("eip" not in found, "예상 외 EIP. 자동 해제하지 않음")
    if "instance" in found and found["instance"]["State"]["Name"] != "terminated":
        iid = s["instance"]
        if found["instance"]["State"]["Name"] != "shutting-down":
            check_attachments(s, found)
            ec.terminate_instances(InstanceIds=[iid])
        ec.get_waiter("instance_terminated").wait(InstanceIds=[iid])
        record(s, f"{iid} terminated")
    for _ in range(25):
        found = inventory(ec, s)
        if "volume" not in found and "eni" not in found:
            break
        time.sleep(5)
    else:
        raise ValueError("EBS 또는 ENI 잔존. ID 및 연결 상태 확인 필요")
    if "sg" in found:
        ec.delete_security_group(GroupId=s["sg"])
    if "rt" in found:
        for a in found["rt"]["Associations"]:
            require(
                not a["Main"] and a.get("SubnetId") == s.get("subnet"),
                "예상 외 라우팅 연결. 자동 해제 중단",
            )
            ec.disassociate_route_table(AssociationId=a["RouteTableAssociationId"])
        ec.delete_route_table(RouteTableId=s["rt"])
    if "subnet" in found:
        ec.delete_subnet(SubnetId=s["subnet"])
    if "igw" in found:
        for a in found["igw"]["Attachments"]:
            require(a["VpcId"] == s.get("vpc"), "다른 VPC에 연결됨")
            ec.detach_internet_gateway(InternetGatewayId=s["igw"], VpcId=s["vpc"])
        ec.delete_internet_gateway(InternetGatewayId=s["igw"])
    if "vpc" in found:
        ec.delete_vpc(VpcId=s["vpc"])
    if "key" in found:
        ec.delete_key_pair(KeyPairId=s["key"])
    time.sleep(5)
    remain = inventory(ec, s)
    require(
        not set(remain) - {"instance"}
        and ("instance" not in remain or remain["instance"]["State"]["Name"] == "terminated"),
        "잔여 자원 확인 필요",
    )
    gone(ec, s)
    record(s, "조회 범위 내 활성 EC2·EBS·ENI·키·SG·RT·Subnet·IGW·VPC 및 태그 EIP 없음")
    s["phase"] = "cleaned"
    save(s)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    for name in ("auth", "inspect", "verify"):
        cmd.add_parser(name)
    cmd.add_parser("prepare").add_argument("--ssh-ip", required=True, type=public)
    deploy = cmd.add_parser("deploy")
    deploy.add_argument("--confirm", required=True)
    deploy.add_argument("--free-tier-confirmed", action="store_true", required=True)
    cmd.add_parser("cleanup").add_argument("--confirm", required=True)
    args = parser.parse_args()
    session, account = auth()
    if args.action == "auth":
        return
    if args.action == "prepare":
        require(
            not STATE.exists() or json.loads(STATE.read_text())["phase"] == "cleaned",
            "미정리 상태 파일 존재. inspect로 점검하세요",
        )
        run = "b31-" + secrets.token_hex(8)
        save({"run": run, "account": account, "ip": args.ssh_ip, "phase": "ready"})
        (LOCAL / "policy.json").write_text(json.dumps(policy(account, run), indent=2) + "\n")
        print(run, "전용 정책 .local/policy.json 생성. 계정 관리자 검토 후 연결 필요")
        return
    require(STATE.exists(), "prepare 먼저 실행")
    s = json.loads(STATE.read_text())
    require(
        s["account"] == account and re.fullmatch("b31-[a-f0-9]{16}", s["run"]),
        "계정 또는 실습 ID 불일치",
    )
    ec = session.client("ec2")
    record(s, s["run"] + " " + args.action)
    if args.action in ("deploy", "cleanup"):
        require(s["run"] == args.confirm, "실습 ID 불일치")
    if args.action == "deploy":
        require(s["phase"] == "ready" and not inventory(ec, s), "중복 배포 금지")
        s["phase"] = "started"
        save(s)
        launch(ec, s)
    elif args.action == "verify":
        verify(ec, s)
    elif args.action == "inspect":
        inventory(ec, s)
    elif args.action == "cleanup":
        cleanup(ec, s)


if __name__ == "__main__":
    os.umask(0o077)
    LOCAL.mkdir(exist_ok=True)
    try:
        with (LOCAL / "lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            main()
    except ClientError as exc:
        print(
            "AWS 오류",
            exc.operation_name,
            exc.response["Error"]["Code"],
            exc.response.get("ResponseMetadata", {}).get("RequestId", ""),
            file=sys.stderr,
        )
        sys.exit(1)
    except (
        ValueError,
        OSError,
        BotoCoreError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as exc:
        print(
            str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
            "실습을 시작했다면 inspect 및 정리 필요",
            file=sys.stderr,
        )
        sys.exit(1)
