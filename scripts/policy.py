"""Generate an identity policy scoped to the authenticated account and one lab."""

REGION = "ap-northeast-2"
OWNER = "137112412989"
CREATE = {
    "CreateVpc": "vpc",
    "CreateSubnet": "subnet",
    "CreateInternetGateway": "internet-gateway",
    "CreateRouteTable": "route-table",
    "CreateSecurityGroup": "security-group",
    "ImportKeyPair": "key-pair",
}
READ = (
    "DescribeImages DescribeInstanceTypes DescribeVpcs DescribeSubnets "
    "DescribeInternetGateways DescribeRouteTables DescribeSecurityGroups "
    "DescribeKeyPairs DescribeInstances DescribeVolumes DescribeAddresses "
    "DescribeNetworkInterfaces"
)


def policy(account, run):
    statements = []
    prefix = f"arn:aws:ec2:{REGION}:{account}:"
    requested = {"aws:RequestTag/Lab": run}
    owned = {"aws:ResourceTag/Lab": run}

    def allow(actions, kinds, conditions=None, *, resources=None):
        statements.append(
            {
                "Effect": "Allow",
                "Action": ["ec2:" + a for a in actions.split()],
                "Resource": resources or [prefix + x + "/*" for x in kinds.split()],
                "Condition": {
                    "StringEquals": {"aws:RequestedRegion": REGION, **(conditions or {})}
                },
            }
        )

    allow(READ, "", resources=["*"])
    # Child creation must check the existing parent VPC via ResourceTag below.
    allow(
        "CreateVpc CreateInternetGateway ImportKeyPair", "vpc internet-gateway key-pair", requested
    )
    allow(
        "CreateSubnet CreateRouteTable CreateSecurityGroup",
        "subnet route-table security-group",
        requested,
    )
    allow(
        "CreateTags",
        " ".join(CREATE.values()) + " instance volume network-interface",
        {**requested, "ec2:CreateAction": [*CREATE, "RunInstances"]},
    )
    allow("CreateSubnet CreateRouteTable CreateSecurityGroup DeleteVpc", "vpc", owned)
    allow("AttachInternetGateway DetachInternetGateway", "vpc internet-gateway", owned)
    allow("AssociateRouteTable DisassociateRouteTable", "route-table subnet", owned)
    allow("CreateRoute DeleteRouteTable", "route-table", owned)
    allow(
        "AuthorizeSecurityGroupIngress AuthorizeSecurityGroupEgress "
        "RevokeSecurityGroupEgress DeleteSecurityGroup",
        "security-group",
        owned,
    )
    allow(
        "DeleteSubnet DeleteInternetGateway DeleteKeyPair TerminateInstances",
        "subnet internet-gateway key-pair instance",
        owned,
    )
    allow("GetConsoleOutput", "instance", owned)
    allow("RunInstances", "subnet security-group key-pair", owned)
    allow(
        "RunInstances", "", {"ec2:Owner": OWNER}, resources=[f"arn:aws:ec2:{REGION}::image/ami-*"]
    )
    allow(
        "RunInstances",
        "instance",
        {**requested, "ec2:InstanceType": "t3.micro", "ec2:MetadataHttpTokens": "required"},
    )
    allow("RunInstances", "volume", {**requested, "ec2:VolumeType": "gp3"})
    statements[-1]["Condition"]["NumericEquals"] = {"ec2:VolumeSize": 8}
    allow("RunInstances", "network-interface", requested)
    return {"Version": "2012-10-17", "Statement": statements}
