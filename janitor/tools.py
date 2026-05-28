import os
import statistics
import requests
import uuid

from datetime import datetime, timedelta, timezone
from google.cloud import compute_v1
from google.cloud import monitoring_v3

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")


def get_compute_instances_list() -> list[dict]:
    """Retrieves a list of all VM instances in the project."""
    client = compute_v1.InstancesClient()
    resp = client.aggregated_list(project=PROJECT_ID)
    instances = []
    for zone, response in resp:
        if response.instances:
            for instance in response.instances:
                instances.append({
                    "project_id": PROJECT_ID,
                    "name": instance.name,
                    "zone": zone.split("/")[-1],
                    "machine_type": instance.machine_type.split("/")[-1],
                    "status": instance.status,
                })
    return instances


def get_compute_instance_stats(instances: list[str]) -> list[dict]:
    """Retrieves CPU and network stats for the given VM instances.

    Args:
        instances: list of strings in format project_id/zone/instance_name
    """
    client = monitoring_v3.MetricServiceClient()
    metric_types = {
        "compute.googleapis.com/instance/cpu/utilization": "cpu_utilization",
        "compute.googleapis.com/instance/network/received_bytes_count": "received_bytes",
        "compute.googleapis.com/instance/network/sent_bytes_count": "sent_bytes",
    }
    period = 600
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(seconds=period)
    interval = monitoring_v3.TimeInterval(start_time=start_time, end_time=end_time)
    aggregation = monitoring_v3.Aggregation(
        alignment_period={"seconds": period},
        per_series_aligner=monitoring_v3.Aggregation.Aligner.ALIGN_MEAN,
    )
    stats = {}
    for instance in instances:
        project_id, zone, instance_name = instance.split("/")
        for metric_type, key_name in metric_types.items():
            filter_str = (
                f'metric.type="{metric_type}" AND '
                f'metric.labels.instance_name="{instance_name}" AND '
                f'resource.type="gce_instance" AND '
                f'resource.labels.project_id="{project_id}" AND '
                f'resource.labels.zone="{zone}"'
            )
            request = monitoring_v3.ListTimeSeriesRequest(
                name=f"projects/{project_id}",
                filter=filter_str,
                interval=interval,
                view=monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                aggregation=aggregation,
            )
            for result in client.list_time_series(request):
                iname = result.metric.labels["instance_name"]
                if iname not in stats:
                    stats[iname] = {
                        "name": iname,
                        "cpu_utilization": 0,
                        "received_bytes": 0,
                        "sent_bytes": 0,
                    }
                points = [p.value.double_value for p in result.points]
                if points:
                    stats[iname][key_name] = statistics.mean(points)
    return list(stats.values())


def get_current_date() -> str:
    """Returns today's date in YYYY-MM-DD format."""
    return datetime.today().strftime("%Y-%m-%d")


def add_days_to_date(current_date: str, days: int) -> str:
    """Adds the given number of days to a date string in YYYY-MM-DD format."""
    new_date = datetime.strptime(current_date, "%Y-%m-%d") + timedelta(days=days)
    return new_date.strftime("%Y-%m-%d")


def trigger_resource_cleaner(project_id: str, vm_names: list) -> str:
    """Calls the remote resource_cleaner_agent via A2A to stop specific VMs.

    Args:
        project_id: The GCP project ID.
        vm_names: List of VM instance names to stop.

    Returns:
        The cleaner agent response text.
    """
    import uuid
    import requests
    import google.auth.transport.requests
    from google.oauth2 import id_token as google_id_token

    A2A_URL = "https://a2a-server-369365029762.us-central1.run.app"
    auth_req = google.auth.transport.requests.Request()
    token = google_id_token.fetch_id_token(auth_req, A2A_URL)

    vm_list = ", ".join(vm_names) if vm_names else "none"
    message_text = (
        f"Stop the following VM instances in GCP project '{project_id}': {vm_list}. "
        f"These have been identified as idle or sandbox resources scheduled for cleanup."
    )

    payload = {
        "jsonrpc": "2.0",
        "method": "message/send",
        "id": str(uuid.uuid4()),
        "params": {
            "message": {
                "messageId": str(uuid.uuid4()),
                "role": "user",
                "parts": [{"text": message_text}],
            }
        },
    }

    resp = requests.post(
        f"{A2A_URL}/a2a/resource_cleaner_agent",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=90,
    )

    if resp.status_code == 200:
        data = resp.json()
        if "result" in data:
            result = data["result"]
            parts = []
            for artifact in result.get("artifacts", []):
                for p in artifact.get("parts", []):
                    if "text" in p:
                        parts.append(p["text"])
            if not parts:
                msg = result.get("message", {})
                for p in msg.get("parts", []):
                    if "text" in p:
                        parts.append(p["text"])
            return "Cleaner agent: " + " ".join(parts) if parts else str(result)[:400]
        elif "error" in data:
            return f"A2A error: {data['error']}"
    return f"HTTP {resp.status_code}: {resp.text[:400]}"

