#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
EE547 HW2 - Problem 3: AWS Resource Inspector

Usage:
  python aws_inspector.py [--region REGION] [--output OUTPUT_FILE] [--format json|table]

Only allowed deps: boto3 + Python stdlib.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import boto3
# botocore is the runtime dependency of boto3; importing exceptions is standard practice.
from botocore.exceptions import NoCredentialsError, PartialCredentialsError, ClientError, EndpointConnectionError

# -----------------------
# Helpers
# -----------------------

def utc_iso(dt):
    if isinstance(dt, str):
        return dt
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def validate_region(region):
    """Validate region using known EC2 regions."""
    session = boto3.session.Session()
    valid = session.get_available_regions("ec2")
    return region in valid

def resolve_region(cli_region):
    """Resolve region precedence: CLI arg -> env/config -> default error."""
    if cli_region:
        return cli_region
    # Let boto3 resolve from env/credentials/config; for S3 some ops are global but we still want a region for EC2.
    session = boto3.session.Session()
    region = session.region_name
    return region

def retry_once(fn, *args, **kwargs):
    """Retry once on network timeouts."""
    try:
        return fn(*args, **kwargs)
    except EndpointConnectionError:
        time.sleep(0.8)
        return fn(*args, **kwargs)

def get_account_identity(sts_client):
    """Auth check via sts:GetCallerIdentity."""
    try:
        resp = retry_once(sts_client.get_caller_identity)
        return {
            "account_id": resp.get("Account"),
            "user_arn": resp.get("Arn")
        }
    except (NoCredentialsError, PartialCredentialsError):
        print("[ERROR] AWS credentials not found or incomplete. Configure via `aws configure` or env vars.", file=sys.stderr)
        sys.exit(1)
    except ClientError as e:
        print(f"[ERROR] Authentication failed: {e}", file=sys.stderr)
        sys.exit(1)
    except EndpointConnectionError:
        print("[ERROR] Network error while calling STS. Please check connectivity.", file=sys.stderr)
        sys.exit(1)

# -----------------------
# Collectors
# -----------------------

def collect_iam(iam_client):
    users_out = []
    try:
        paginator = iam_client.get_paginator("list_users")
        for page in paginator.paginate():
            for u in page.get("Users", []):
                username = u.get("UserName")
                user_entry = {
                    "username": username,
                    "user_id": u.get("UserId"),
                    "arn": u.get("Arn"),
                    "create_date": utc_iso(u.get("CreateDate")),
                    "last_activity": None,
                    "attached_policies": []
                }
                # last activity: PasswordLastUsed via get_user (may be missing)
                try:
                    gu = iam_client.get_user(UserName=username)
                    pwd_last = gu.get("User", {}).get("PasswordLastUsed")
                    user_entry["last_activity"] = utc_iso(pwd_last) if pwd_last else None
                except ClientError:
                    # permission denied or user without console password
                    pass
                # attached policies
                try:
                    pol_paginator = iam_client.get_paginator("list_attached_user_policies")
                    for pol_page in pol_paginator.paginate(UserName=username):
                        for p in pol_page.get("AttachedPolicies", []):
                            user_entry["attached_policies"].append({
                                "policy_name": p.get("PolicyName"),
                                "policy_arn": p.get("PolicyArn"),
                            })
                except ClientError:
                    # permission denied
                    pass
                users_out.append(user_entry)
        return users_out, None
    except ClientError as e:
        return [], f"[WARNING] Access denied for IAM operations - skipping user enumeration ({e.response.get('Error', {}).get('Code')})."
    except EndpointConnectionError:
        # retry once wrapped already via paginator? We handle as skip.
        return [], "[WARNING] Network error while listing IAM users - skipping."

def collect_ec2(ec2_client):
    instances_out = []
    try:
        paginator = ec2_client.get_paginator("describe_instances")
        image_ids = set()
        for page in paginator.paginate():
            for r in page.get("Reservations", []):
                for inst in r.get("Instances", []):
                    iid = inst.get("InstanceId")
                    itype = inst.get("InstanceType")
                    state = (inst.get("State") or {}).get("Name")
                    pub_ip = inst.get("PublicIpAddress")
                    priv_ip = inst.get("PrivateIpAddress")
                    az = (inst.get("Placement") or {}).get("AvailabilityZone")
                    launch = utc_iso(inst.get("LaunchTime"))
                    ami_id = inst.get("ImageId")
                    if ami_id:
                        image_ids.add(ami_id)
                    sgs = [sg.get("GroupId") for sg in inst.get("SecurityGroups", [])]
                    tags = {t.get("Key"): t.get("Value") for t in inst.get("Tags", []) if t.get("Key")}

                    instances_out.append({
                        "instance_id": iid,
                        "instance_type": itype,
                        "state": state,
                        "public_ip": pub_ip,
                        "private_ip": priv_ip,
                        "availability_zone": az,
                        "launch_time": launch,
                        "ami_id": ami_id,
                        "ami_name": None,  # fill later
                        "security_groups": sgs,
                        "tags": tags
                    })

        # Resolve AMI names in batch
        if image_ids:
            try:
                # describe_images has per-account visibility; unknown AMIs will be ignored
                resp = ec2_client.describe_images(ImageIds=list(image_ids))
                name_by_id = {img.get("ImageId"): img.get("Name") for img in resp.get("Images", [])}
            except ClientError:
                name_by_id = {}
            for it in instances_out:
                if it["ami_id"]:
                    it["ami_name"] = name_by_id.get(it["ami_id"])
        return instances_out, None
    except ClientError as e:
        return [], f"[WARNING] EC2 describe_instances failed - skipping instances ({e.response.get('Error', {}).get('Code')})."
    except EndpointConnectionError:
        return [], "[WARNING] Network error while describing EC2 instances - skipping."

def collect_sg(ec2_client):
    sgs_out = []
    try:
        paginator = ec2_client.get_paginator("describe_security_groups")
        for page in paginator.paginate():
            for g in page.get("SecurityGroups", []):
                inbound = []
                for ip_perm in g.get("IpPermissions", []):
                    proto = ip_perm.get("IpProtocol")
                    # port range
                    if proto in ("-1", None):
                        port_range = "all"
                    else:
                        fr = ip_perm.get("FromPort")
                        to = ip_perm.get("ToPort")
                        if fr is None or to is None:
                            port_range = "all"
                        else:
                            port_range = f"{fr}-{to}"
                    # sources
                    for rng in ip_perm.get("IpRanges", []):
                        inbound.append({
                            "protocol": "all" if proto in ("-1", None) else proto,
                            "port_range": port_range,
                            "source": rng.get("CidrIp")
                        })
                    for rng6 in ip_perm.get("Ipv6Ranges", []):
                        inbound.append({
                            "protocol": "all" if proto in ("-1", None) else proto,
                            "port_range": port_range,
                            "source": rng6.get("CidrIpv6")
                        })

                outbound = []
                for ip_perm in g.get("IpPermissionsEgress", []):
                    proto = ip_perm.get("IpProtocol")
                    if proto in ("-1", None):
                        port_range = "all"
                    else:
                        fr = ip_perm.get("FromPort")
                        to = ip_perm.get("ToPort")
                        if fr is None or to is None:
                            port_range = "all"
                        else:
                            port_range = f"{fr}-{to}"
                    for rng in ip_perm.get("IpRanges", []):
                        outbound.append({
                            "protocol": "all" if proto in ("-1", None) else proto,
                            "port_range": port_range,
                            "destination": rng.get("CidrIp")
                        })
                    for rng6 in ip_perm.get("Ipv6Ranges", []):
                        outbound.append({
                            "protocol": "all" if proto in ("-1", None) else proto,
                            "port_range": port_range,
                            "destination": rng6.get("CidrIpv6")
                        })

                sgs_out.append({
                    "group_id": g.get("GroupId"),
                    "group_name": g.get("GroupName"),
                    "description": g.get("Description"),
                    "vpc_id": g.get("VpcId"),
                    "inbound_rules": inbound,
                    "outbound_rules": outbound
                })
        return sgs_out, None
    except ClientError as e:
        return [], f"[WARNING] Access denied for Security Groups - skipping ({e.response.get('Error', {}).get('Code')})."
    except EndpointConnectionError:
        return [], "[WARNING] Network error while describing Security Groups - skipping."

def collect_s3(s3_client):
    buckets_out = []
    try:
        resp = retry_once(s3_client.list_buckets)
        for b in resp.get("Buckets", []):
            bname = b.get("Name")
            cdate = utc_iso(b.get("CreationDate"))
            # region
            try:
                lr = s3_client.get_bucket_location(Bucket=bname)
                loc = lr.get("LocationConstraint")
                # us-east-1 is None in legacy API
                region = loc if loc else "us-east-1"
            except ClientError:
                region = None

            # Count & size (approx) – use list_objects_v2 pagination
            obj_count = 0
            size_bytes = 0
            try:
                paginator = s3_client.get_paginator("list_objects_v2")
                for page in paginator.paginate(Bucket=bname):
                    for obj in page.get("Contents", []) if page.get("Contents") else []:
                        obj_count += 1
                        size_bytes += int(obj.get("Size") or 0)
            except ClientError as e:
                print(f"[ERROR] Failed to access S3 bucket '{bname}': {e.response.get('Error', {}).get('Message', 'Access Denied')}", file=sys.stderr)

            buckets_out.append({
                "bucket_name": bname,
                "creation_date": cdate,
                "region": region,
                "object_count": obj_count,
                "size_bytes": size_bytes
            })
        return buckets_out, None
    except ClientError as e:
        return [], f"[WARNING] S3 list buckets failed - skipping ({e.response.get('Error', {}).get('Code')})."
    except EndpointConnectionError:
        return [], "[WARNING] Network error while listing S3 buckets - skipping."

# -----------------------
# Output formatting
# -----------------------

def build_json(account, region, iam_users, ec2_instances, s3_buckets, sgroups):
    now = datetime.now(timezone.utc)
    summary = {
        "total_users": len(iam_users),
        "running_instances": sum(1 for i in ec2_instances if i.get("state") == "running"),
        "total_buckets": len(s3_buckets),
        "security_groups": len(sgroups)
    }
    return {
        "account_info": {
            "account_id": account.get("account_id"),
            "user_arn": account.get("user_arn"),
            "region": region,
            "scan_timestamp": utc_iso(now)
        },
        "resources": {
            "iam_users": iam_users,
            "ec2_instances": ec2_instances,
            "s3_buckets": s3_buckets,
            "security_groups": sgroups
        },
        "summary": summary
    }

def print_table(j):
    ai = j["account_info"]
    res = j["resources"]
    print(f"AWS Account: {ai.get('account_id')} ({ai.get('region')})")
    # Example uses "UTC"
    ts = ai.get("scan_timestamp", "")
    print(f"Scan Time: {ts.replace('T', ' ').replace('Z', ' UTC')}")
    print()

    # IAM USERS
    users = res.get("iam_users", [])
    print(f"IAM USERS ({len(users)} total)")
    print(f"{'Username':20} {'Create Date':16} {'Last Activity':16} {'Policies'}")
    for u in users:
        create_d = (u.get("create_date") or "")[:10]
        last_act = (u.get("last_activity") or "")[:10]
        pol_count = len(u.get("attached_policies") or [])
        print(f"{u.get('username','-'):20} {create_d:16} {last_act:16} {pol_count}")
    print()

    # EC2 INSTANCES
    ec2s = res.get("ec2_instances", [])
    running = sum(1 for i in ec2s if i.get("state") == "running")
    stopped = sum(1 for i in ec2s if i.get("state") == "stopped")
    print(f"EC2 INSTANCES ({running} running, {stopped} stopped)")
    print(f"{'Instance ID':20} {'Type':10} {'State':9} {'Public IP':16} {'Launch Time'}")
    for i in ec2s:
        lt = (i.get("launch_time") or "").replace('T', ' ')[:16]
        pub = i.get("public_ip") or "-"
        print(f"{i.get('instance_id','-'):20} {i.get('instance_type','-'):10} {i.get('state','-'):9} {pub:16} {lt}")
    print()

    # S3 BUCKETS
    bks = res.get("s3_buckets", [])
    print(f"S3 BUCKETS ({len(bks)} total)")
    print(f"{'Bucket Name':24} {'Region':10} {'Created':12} {'Objects':8} {'Size (MB)'}")
    for b in bks:
        created = (b.get("creation_date") or "")[:10]
        sz_mb = "~{:.1f}".format((b.get("size_bytes") or 0)/ (1024*1024))
        print(f"{b.get('bucket_name','-'):24} {str(b.get('region') or '-'):10} {created:12} {str(b.get('object_count') or 0):8} {sz_mb}")
    print()

    # SECURITY GROUPS
    sgs = res.get("security_groups", [])
    print(f"SECURITY GROUPS ({len(sgs)} total)")
    print(f"{'Group ID':14} {'Name':14} {'VPC ID':14} {'Inbound Rules'}")
    for g in sgs:
        print(f"{g.get('group_id','-'):14} {g.get('group_name','-'):14} {str(g.get('vpc_id') or '-'):14} {len(g.get('inbound_rules') or [])}")

# -----------------------
# Main
# -----------------------

def main():
    parser = argparse.ArgumentParser(description="AWS Resource Inspector")
    parser.add_argument("--region", type=str, help="AWS region to inspect (default: from config)")
    parser.add_argument("--output", type=str, help="Output file path (default: stdout)")
    parser.add_argument("--format", type=str, choices=["json", "table"], default="json", help="Output format (default: json)")
    args = parser.parse_args()

    region = resolve_region(args.region)

    if not region:
        print("[ERROR] No region provided and none found in configuration. Use --region or set AWS_DEFAULT_REGION.", file=sys.stderr)
        sys.exit(1)

    if not validate_region(region):
        # Per spec: invalid regions must be rejected
        print("[ERROR] Invalid region specified.", file=sys.stderr)
        sys.exit(2)

    # Create clients
    session = boto3.session.Session(region_name=region)
    sts_client = session.client("sts")
    s3_client = session.client("s3")
    iam_client = session.client("iam")
    ec2_client = session.client("ec2")

    # Auth check
    identity = get_account_identity(sts_client)

    # Collect
    iam_users, warn_iam = collect_iam(iam_client)
    ec2_instances, warn_ec2 = collect_ec2(ec2_client)
    s3_buckets, warn_s3 = collect_s3(s3_client)
    sgroups, warn_sg = collect_sg(ec2_client)

    # Empty-type messages per spec (not an error)
    if not ec2_instances:
        print(f"[WARNING] No EC2 instances found in {region}", file=sys.stderr)

    # Print warnings from collectors
    for w in (warn_iam, warn_ec2, warn_s3, warn_sg):
        if w:
            print(w, file=sys.stderr)

    # Build output
    j = build_json(identity, region, iam_users, ec2_instances, s3_buckets, sgroups)

    out_str = ""
    if args.format == "json":
        out_str = json.dumps(j, indent=4, ensure_ascii=False)
    else:
        # table printed directly to stdout (unless output file requested)
        # to keep --output behavior consistent, we render to a string buffer
        from io import StringIO
        buf = StringIO()
        # temporarily redirect stdout
        _stdout = sys.stdout
        sys.stdout = buf
        try:
            print_table(j)
        finally:
            sys.stdout = _stdout
        out_str = buf.getvalue()

    # Write
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(out_str)
    else:
        print(out_str)

if __name__ == "__main__":
    main()