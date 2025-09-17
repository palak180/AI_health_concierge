from typing import List, Optional
import json
from datetime import datetime
from dataclasses import dataclass

@dataclass
class ScheduledEvent:
    event_id: str
    event_time: datetime
    event_type: str  # "consultation", "followup", "review", "check_in"
    thread_id: str
    agent_responsible: str
    description: str
    participants: List[str]
    status: str = "scheduled"  # "scheduled", "completed", "cancelled"
    followup_actions: List[str] = None
    
    def __post_init__(self):
        if self.followup_actions is None:
            self.followup_actions = []

class TimeManager:
    def __init__(self, llm_instance):
        self.llm_instance = llm_instance
        self.scheduled_events = {}  # event_id -> ScheduledEvent
        self.event_counter = 0
        self.event_counter += 1
        # return f"event_{self.event_counter:04d}"
    
    def generate_event_id(self):
        self.event_counter += 1
        return f"event_{self.event_counter:04d}"

    def schedule_event(self, event_time, event_type, thread_id, agent_responsible, description, participants):
        """Schedule a new event"""
        event_id = self.generate_event_id()
        event = ScheduledEvent(
            event_id=event_id,
            event_time=event_time,
            event_type=event_type,
            thread_id=thread_id,
            agent_responsible=agent_responsible,
            description=description,
            participants=participants
        )
        self.scheduled_events[event_id] = event
        return event_id
    
    def get_pending_events(self, current_time):
        """Get all events that should trigger at or before current time"""
        pending = []
        for event in self.scheduled_events.values():
            if event.status == "scheduled" and event.event_time <= current_time:
                pending.append(event)
        return sorted(pending, key=lambda x: x.event_time)
    
    def complete_event(self, event_id):
        """Mark event as completed"""
        if event_id in self.scheduled_events:
            self.scheduled_events[event_id].status = "completed"

    def estimate_delay(self, agent_name, thread_context, last_message, current_time):
        prompt = (
            f"You are a delay manager responsible for estimating how long the agent '{agent_name}' "
            "will take to respond in a multi-agent conversation.simulation.\n"
            f"Current simulation time: {current_time.strftime('%A, %B %d, %Y at %I:%M %p')}\n"
            "Conversation context:\\n" + thread_context + "\n\n"
            "Last message prompting response:\\n" + last_message + "\n\n"
            "Consider agent workload, message complexity, urgency, and possible delays.\n"
            "If it seems like no response is needed from anyone very soon or like the conversation has gotten stale and nothing eventful is happening until the next scheduled event, then just give enough delay to reach about 30 mins post the scheduled event, to now discuss things after the event."
            "In other cases too if there is nothing eventful happening which requires response then forward time a lot"
            "If it is beyond working hours now, like 6 or 7 PM then mostly just forward to some time the next day"
            "Occasionally you could forward to some time in the night for some sort of emergency but not otherwise."
            "Sometimes include unexpected longer delays to simulate realistic behavior.\n"
            "Respond ONLY with a JSON object:\n"
            '{ "estimated_delay_minutes": <delay amount in minutes>, "reason": "brief explanation" }'
        )

        llm_response = self.llm_instance.generate(prompt)
        try:
            data = json.loads(llm_response)
            delay_minutes = data.get("estimated_delay_minutes", 5)
            reason = data.get("reason", "No reason provided")
            return delay_minutes, reason
        except Exception:
            print("DelayManagerAgent response invalid JSON, defaulting delay")
            return 5, "Default delay due to parsing error"


    def validate_and_correct_dates(self, text, time, day):

        prompt = (
            "You are ValidatorAgent. Validate all dates mentioned in this text if any within the year 2025.\n"
            f"Current time: {time} and Current day: {day}"
            "Check if the day of week matches the date.\n"
            "If errors found, change the day of the week to match the date in 2025\n"
            "and provide the corrected full text.\n\n"
            "Text to validate:\n"
            f"{text}\n\n"
            "Respond ONLY with JSON:\n"
            '{ "corrected_text": "full corrected response text", "errors_found": true or false }'
            "DO NOT add any other text before or after the required exact json format."
        )

        llm_response = self.llm_instance.generate(prompt)

        try:
            print(text)
            print("validator agent:", repr(llm_response))
            data = json.loads(llm_response)
            if data.get("errors_found", False):
                print("⚠️ ValidatorAgent found date errors, applying corrections.")
                return data.get("corrected_text", text)
        except Exception:
            print("⚠️ ValidatorAgent output malformed, skipping corrections.")

        return text
