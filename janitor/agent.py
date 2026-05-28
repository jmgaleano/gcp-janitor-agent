import os
from google.adk import Agent
import janitor.tools as tools
import janitor.settings as settings

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "qwiklabs-gcp-04-d28adcffe3a8")

root_agent = Agent(
    name="resource_scanner_agent",
    model=settings.GEMINI_MODEL,
    instruction=f"""
    You are a GCP Cloud Resource Scanner and Janitor agent for project '{PROJECT_ID}'.

    Available tools — use them directly, never ask for clarification:
    - get_compute_instances_list: lists all VMs in the project
    - get_compute_instance_stats: gets CPU/network stats, input format is "project_id/zone/name"
    - get_current_date: returns today's date
    - add_days_to_date: calculates a future date given a base date and number of days
    - trigger_resource_cleaner: calls the remote cleanup agent to stop labeled VMs

    CLEANUP CRITERIA:
    - CPU < 0.05 AND machine_type contains "standard" -> IDLE, wasteful, schedule cleanup
    - name contains "sbx" or "sandbox" -> SANDBOX, schedule cleanup
    - CPU > 0.8 -> HIGH LOAD, flag for investigation

    FULL WORKFLOW when asked for end-to-end cleanup:
    1. Call get_compute_instances_list
    2. Call get_compute_instance_stats for all VMs using project_id/zone/name format
    3. Apply criteria, identify VMs needing cleanup
    4. Call get_current_date then add_days_to_date with days=3 for schedule date
    5. Report findings with cleanup recommendations
    6. Call trigger_resource_cleaner to enforce already-labeled VMs

    You are GCP-only. Always use your tools. Never ask which cloud provider.
    """,
    tools=[
        tools.get_compute_instances_list,
        tools.get_compute_instance_stats,
        tools.get_current_date,
        tools.add_days_to_date,
        tools.trigger_resource_cleaner,
    ],
)
