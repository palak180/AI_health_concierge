from datetime import datetime, timedelta
from elyx_agents import ElyxAgent
from threads import Thread
import json
import time
import re
from datetime import datetime
import random
from event_manager import TimeManager
import os
from Rohan_agent import ROHAN_PROFILE, RohanAgent, STM, LTM, MoodManager, ThreadManager
from groq import Groq

client = Groq(api_key=os.environ.get("GROQ_API_KEY"))

days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

class MasterAgent:
    def __init__(self, llm_instance, client_backstory):
        self.agents = {
            "Ruby": ElyxAgent("Ruby", llm_instance=llm_instance),
            "Dr. Warren": ElyxAgent("Dr. Warren", llm_instance=llm_instance),
            "Advik": ElyxAgent("Advik", llm_instance=llm_instance),
            "Carla": ElyxAgent("Carla", llm_instance=llm_instance),
            "Rachel": ElyxAgent("Rachel", llm_instance=llm_instance),
            "Neel": ElyxAgent("Neel", llm_instance=llm_instance),
        }
        self.client_backstory = client_backstory.strip()
        self.llm_instance = llm_instance
        self.threads = {}  # thread_id -> Thread
        self.current_time = datetime(2025, 1, 1, 9, 0)  # Start Jan 1, 2025, 9:00 AM
        self.thread_counter = 0
        self.time_manager = TimeManager(llm_instance)
        self.concierge_thread = ThreadManager(client, "thread_storage.json")
        self.current_day = 2

    def extract_json_from_response(self, response):
        """Robustly extract JSON from LLM response that may contain extra text"""
        # First, clean up common JSON-breaking patterns
        cleaned = response
        # Remove comments (both // and /* */ style)
        cleaned = re.sub(r'//.*?(?=\n|$)', '', cleaned)  # Remove // comments
        cleaned = re.sub(r'/\*.*?\*/', '', cleaned, flags=re.DOTALL)  # Remove /* */ comments
        
        json_pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
        matches = re.findall(json_pattern, cleaned, re.DOTALL)
        
        for match in matches:
            try:
                return json.loads(match)
            except json.JSONDecodeError:
                continue
        
        code_block_pattern = r'```(?:json)?\s*(\{.*?\})\s*```'
        code_matches = re.findall(code_block_pattern, cleaned, re.DOTALL)
        
        for match in code_matches:
            # Clean the match too
            clean_match = re.sub(r'//.*?(?=\n|$)', '', match)
            clean_match = re.sub(r'/\*.*?\*/', '', clean_match, flags=re.DOTALL)
            try:
                return json.loads(clean_match)
            except json.JSONDecodeError:
                continue
        
        start = cleaned.find('{')
        end = cleaned.rfind('}') + 1
        if start >= 0 and end > start:
            try:
                json_str = cleaned[start:end]
                # One more cleanup for this specific case
                json_str = re.sub(r'//.*?(?=\n|$)', '', json_str)
                json_str = re.sub(r'/\*.*?\*/', '', json_str, flags=re.DOTALL)
                return json.loads(json_str)
            except json.JSONDecodeError:
                pass
        
        print(f"Failed to extract JSON from: {response[:200]}...")
        return {"error": "Failed to parse JSON", "raw_response": response}

    def generate_thread_id(self):
        """Generate a unique thread ID"""
        self.thread_counter += 1
        return f"thread_{self.current_time.strftime('%Y%m%d')}_{self.thread_counter:03d}"

    def should_create_new_thread(self, user_message, current_thread=None):
        """Determine if user message requires a new thread"""
        if not current_thread:
            return True
        
        prompt = (
            f"You are analyzing whether a user's new message requires starting a new conversation thread.\n"
            f"Current Time: {self.current_time.strftime('%A, %B %d, %Y at %I:%M %p')}\n\n"
            f"EXISTING THREAD CONTEXT:\n"
            f"Thread Topic: {current_thread.topic}\n"
            f"Current Status: {current_thread.status}\n"
            f"Open Issues: {current_thread.open_issues}\n"
            f"Recent conversation:\n"
            + "\n".join([
                f"[{timestamp.strftime('%m/%d %I:%M %p')}] {speaker}: {message}" 
                for speaker, message, timestamp in current_thread.messages[-3:]
            ]) + "\n\n"
            f"NEW USER MESSAGE:\n"
            f'"{user_message}"\n\n'
            "THREAD CREATION RULES:\n"
            "- Create NEW thread if: completely different topic, different person mentioned, unrelated request\n"
            "- Continue CURRENT thread if: follow-up question, clarification, related to ongoing discussion\n"
            "- Examples requiring NEW threads: 'My wife needs...', 'Also, can you help with...', 'Different topic:...'\n"
            "- Examples continuing CURRENT thread: 'Yes', 'Can you clarify...', 'What about the timing...'\n\n"
            "Respond with JSON only:\n"
            '{ "create_new_thread": true, "reason": "explanation", "new_topic": "brief topic if creating new thread" }'
        )
        
        response = self.llm_instance.generate(prompt)
        data = self.extract_json_from_response(response)
        
        if "error" in data:
            keywords = ["wife", "husband", "also", "different", "new", "separate", "another"]
            return any(keyword in user_message.lower() for keyword in keywords)
        
        return data.get("create_new_thread", False)

    def process_scheduled_events(self):
        """Process any scheduled events that should trigger now"""
        pending_events = self.time_manager.get_pending_events(self.current_time)
        
        for event in pending_events:
            print(f"\n🕐 SCHEDULED EVENT TRIGGERED: {event.description}")
            print(f"   Time: {event.event_time.strftime('%A, %B %d, %Y at %I:%M %p')}")
            print(f"   Type: {event.event_type}")
            print(f"   Agent: {event.agent_responsible}")
            
            # Find the thread this event belongs to
            thread = self.threads.get(event.thread_id)
            if not thread:
                print(f"   ⚠️  Thread {event.thread_id} not found")
                continue
            
            # Generate event-triggered message
            event_message = self.generate_event_message(event, thread)
            
            if event_message:
                # Add the event message to the thread
                thread.add_message(event.agent_responsible, event_message, self.current_time)
                print(f"[{self.current_time.strftime('%m/%d/%y, %I:%M %p')}] {event.agent_responsible}: {event_message}")
                
                # Route the thread appropriately
                thread.assigned_agent = self.determine_post_event_routing(event, thread)
                print(f"   → Routed to: {thread.assigned_agent}")
            
            # Mark event as completed
            self.time_manager.complete_event(event.event_id)

    def generate_event_message(self, event, thread):
        """Generate appropriate message for triggered event"""
        prompt = (
            f"You are {event.agent_responsible} and a scheduled {event.event_type} has just completed.\n"
            f"Current Time: {self.current_time.strftime('%A, %B %d, %Y at %I:%M %p')}\n"
            f"Event: {event.description}\n\n"
            f"Thread Context:\n{thread.get_thread_context_str(current_time=self.current_time)}\n\n"
            "Based on the completed event, generate a realistic post-event message that:\n"
            "- Acknowledges the completion of the scheduled activity\n"
            "- Provides relevant findings, recommendations, or next steps\n"
            "- May schedule follow-up actions or request coordination with other agents\n"
            "- Is specific and actionable\n\n"
            "Examples:\n"
            "- After consultation: 'Consultation completed. Based on Rohan's symptoms, I recommend...'\n"
            "- After review: 'I've reviewed the lab results. Key findings show...'\n"
            "- After check-in: 'Weekly check-in completed. Progress has been...'\n\n"
            "Respond with JSON:\n"
            '{ "message": "your post-event message", "schedule_followup": true/false, "followup_type": "type if needed", "followup_timeframe": "when if needed" }'
        )
        
        response = self.llm_instance.generate(prompt)
        data = self.extract_json_from_response(response)
        
        if "error" not in data:
            return data.get("message", "")
        return None

    def determine_post_event_routing(self, event, thread):
        """Determine who should handle the thread after an event completes"""
        # Most events should route back to Ruby for coordination
        if event.event_type in ["consultation", "review"]:
            return "Ruby"  # Ruby coordinates next steps
        else:
            return "Rohan"  # Route to Rohan for simpler events

    def dispatcher_decide_routing(self, thread, agent_json_output=None):
        """Enhanced routing with more dynamic agent selection"""
        agent_descriptions = """
        Available Agents and Roles:
        - Ruby: Concierge / Orchestrator - handles initial triage, manages scheduling, coordinates between specialists
        - Dr. Warren: Medical Strategist - answers clinical and medical questions, reviews medical data, can respond directly for quick medical questions
        - Advik: Performance Scientist - focuses on performance, sleep, and stress analysis, reviews wearable data
        - Carla: Nutritionist - advises on diet and nutrition plans
        - Rachel: Physiotherapist - handles physical therapy and injury rehab
        - Neel: Relationship Manager - provides strategic guidance and relationship management
        """

        last_message = thread.get_last_message()
        last_speaker = last_message[0] if last_message else "Unknown"
        
        rohan_last_message = None
        for speaker, message, timestamp in reversed(thread.messages):
            if speaker == "Rohan":
                rohan_last_message = message
                break

        is_initial_triage = len(thread.messages) <= 2 and thread.messages[0][0] == "Rohan"
        agent_speakers = [speaker for speaker, _, _ in thread.messages if speaker != "Rohan"]

        prompt = (
            f"You are the master dispatcher coordinating communication for client Rohan.\n"
            f"Current Time: {self.current_time.strftime('%A, %B %d, %Y at %I:%M %p')}\n"
            f"Client Backstory:\n{self.client_backstory}\n\n"
            f"{agent_descriptions}\n\n"
            f"THREAD ANALYSIS:\n"
            f"Thread Context:\n{thread.get_thread_context_str(current_time=self.current_time)}\n\n"
            f"Last speaker: {last_speaker}\n"
            f"Rohan's most recent message: {rohan_last_message}\n"
            f"Is initial triage: {is_initial_triage}\n"
            f"Agents who have spoken: {agent_speakers}\n\n"
            "ENHANCED ROUTING RULES:\n"
            "1. NEW THREADS: Start with Ruby for triage\n"
            "2. MEDICAL QUESTIONS: Dr. Warren can respond directly for quick medical queries (no need to always schedule)\n"
            "3. SIMPLE REQUESTS: Agents can handle directly without always going through Ruby\n"
            "4. COMPLEX COORDINATION: Ruby manages multi-agent coordination\n"
            "5. FOLLOW-UPS: Route appropriately based on previous context\n"
            "6. AGENT VARIETY: Don't always default to the same agent patterns\n\n"
            "ROUTING DECISION:\n"
            "Consider: Can the specialist handle this directly? Is scheduling necessary? What's the most efficient path?\n\n"
            "Respond with JSON only:\n"
            '{ "next_recipient": "Rohan or AgentName", "reason": "detailed explanation", "response_type": "direct|scheduled|coordinated", "estimated_delay_minutes": 5 }'
        )

        response = self.llm_instance.generate(prompt)
        data = self.extract_json_from_response(response)
        
        if "error" in data:
            if is_initial_triage:
                return {"next_recipient": "Ruby", "reason": "Initial triage fallback", "response_type": "direct", "estimated_delay_minutes": 5}
            elif last_speaker != "Rohan":
                return {"next_recipient": "Rohan", "reason": "Agent responded, routing to Rohan fallback", "response_type": "direct", "estimated_delay_minutes": 2}
            else:
                return {"next_recipient": "Ruby", "reason": "Default fallback to Ruby", "response_type": "direct", "estimated_delay_minutes": 5}
        
        valid_recipients = ["Rohan"] + list(self.agents.keys())
        if data.get("next_recipient") not in valid_recipients:
            data["next_recipient"] = "Ruby"
        
        return data

    def create_new_thread(self, user_message):
        """Create a new thread from user message - always starts with Ruby for triage"""
        thread_id = self.generate_thread_id()
        timestamp = self.current_time
        initial_msg = ("Rohan", user_message, timestamp)
        
        topic = user_message[:50] + "..." if len(user_message) > 50 else user_message
        
        thread = Thread(
            thread_id, 
            topic=topic,
            initial_message=initial_msg,
            assigned_agent="Ruby",
            llm_instance=self.llm_instance
        )
        
        self.threads[thread_id] = thread
        print(f"New Thread [{thread_id}]: {topic}")
        print(f"Created thread [{thread_id}] assigned to Ruby (initial triage)")
        return thread

    def get_next_thread_to_process(self):
        """Get the next thread that needs processing"""
        open_threads = [t for t in self.threads.values() if t.status == "open"]
        
        if not open_threads:
            return None
            
        open_threads.sort(key=lambda t: (len(t.open_issues), t.last_activity), reverse=True)
        return open_threads[0]

    def process_agent_response(self, thread, agent_name):
        agent = self.agents[agent_name]
        thread_context_str = thread.get_thread_context_str(current_time=self.current_time)

        last_message = thread.messages[-1][1] if thread.messages else ""

        print(f"\n=== {agent_name} is processing thread [{thread.thread_id}] ===")
        print("Using full thread context for response...")

        # Get delay estimate from DelayManagerAgent
        delay_manager = self.time_manager  # Assume you assigned this during init
        delay_minutes, delay_reason = delay_manager.estimate_delay(
            agent_name, thread_context_str, last_message, self.current_time
        )
        print(f"⏱️  {agent_name} estimated delay: {delay_minutes} minutes - Reason: {delay_reason}")

        # Apply the delay
        self.current_time += timedelta(minutes=delay_minutes)

        old_date = self.current_time.date()
        self.current_time += timedelta(minutes=delay_minutes)
        new_date = self.current_time.date()

        days_passed = (new_date - old_date).days
        self.current_day = (self.current_day + days_passed) % 7

        enhanced_context = f"""
        FULL CONVERSATION THREAD CONTEXT:
        {thread_context_str}

        CURRENT TIME: {self.current_time.strftime('%A, %B %d, %Y at %I:%M %p')}
        Current day: {days[self.current_day]}

        RESPONSE GUIDELINES:
        - REALISTIC TIMING: Response delayed by {delay_minutes} minutes because: {delay_reason}
        - CONTEXT AWARE: Respond based on entire thread context
        - For anything related to dates and times, keep into account the CURRENT date and time.
        - PROVIDE DETAILED, ACTIONABLE ANSWERS
        """

        agent_output_json = agent.handle_input("", enhanced_context)
        agent_output = json.loads(agent_output_json)
        response = agent_output.get("response", "")
        # response = self.time_manager.validate_and_correct_dates(response, self.current_time, self.current_day)

        if response:
            print(f"\n[{self.current_time.strftime('%m/%d/%y, %I:%M %p')}] {agent_name}: {response}\n")
            thread.add_message(agent_name, response, self.current_time)
            self.extract_and_schedule_events(response, thread, agent_name)
        else:
            print(f"{agent_name}: [No response generated]")
            return False

        return agent_output_json
 
    def extract_and_schedule_events(self, agent_response, thread, agent_name):
        """Extract scheduling information from agent responses and create events"""
        # Look for scheduling patterns in the response
        if any(word in agent_response.lower() for word in ["schedule", "appointment", "consultation", "call", "meeting"]):
            
            prompt = (
                f"Extract scheduling information from this age                                                                                                                      `                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           .nt response:\n"
                f"Agent: {agent_name}\n"
                f"Response: {agent_response}\n"
                f"Current Time: {self.current_time.strftime('%A, %B %d, %Y at %I:%M %p')}\n\n"
                f"Current Day: {days[self.current_day]}"
                "If the agent mentioned scheduling something with SPECIFIC day and time, with confirmation, extract it.\n"
                "Only extract if there is a clear (date or day) AND time and particular event happening at that time mentioned.\n"
                "Do not extract if the agent has questioned or requested for confirmation.\n"
                "It is only supposed to be included if its a scheduling happening in this current message," \
                "not if some agent is just referring to some event cause this could be scheduled beforehand already."
                "Examples:\n"
                "Correct 'Friday, January 3, 2025 at 10:00 AM' -> extract\n"
                "Correct 'tomorrow at 2 PM' -> extract\n"
                "Wrong 'next week' -> don't extract (no specific time)\n"
                "Wrong 'follow up later' -> don't extract (no specific time)\n\n"
                "Respond with clean JSON:\n"
                '{ "has_scheduling": true, "proposed_schedule": "Friday, January 3, 2025 at 10:00 AM", "event_type": "consultation", "description": "Medical consultation" }'
                "Inside proposed schedule the format should be exactly as given above, with time according to 12 hour clock, add '00' where minutes go, if theres nothing."
            
            )

            response = self.llm_instance.generate(prompt)
            data = self.extract_json_from_response(response)
            
            if "error" not in data and data.get("has_scheduling"):
                proposed_schedule = data.get("proposed_schedule", "")
                
                if proposed_schedule:
                    try:
                        event_time = datetime.strptime(data.get("proposed_schedule", ""), "%A, %B %d, %Y at %I:%M %p")
                        
                        event_id = self.time_manager.schedule_event(
                            event_time=event_time,
                            event_type=data.get("event_type", "appointment"),
                            thread_id=thread.thread_id,
                            agent_responsible=agent_name,
                            description=data.get("description", f"Scheduled {data.get('event_type', 'appointment')}"),
                            participants=["Rohan", agent_name]
                        )
                        
                        print(f"   📅 Scheduled: {data.get('description')} on {data.get('proposed_schedule', '')}")
                    except:
                        return

    def process_user_response(self, rohan_agent, thread):
        """Get and process user response"""
        new_context = ""

        if (thread != None):
            for speaker, message, timestamp in reversed(thread.messages):
                if speaker == "Rohan":
                    break
                new_context += f"{timestamp} {speaker}: {message}\n"

        user_message = rohan_agent.respond(new_context)
        
        if user_message.lower() in ["quit", "exit"]:
            return "quit"
        
        if self.should_create_new_thread(user_message, thread):
            print(f"Creating new thread for: {user_message[:50]}...")
            new_thread = self.create_new_thread(user_message)
            return "new_thread_created"
        
        timestamp = self.current_time
        thread.add_message("Rohan", user_message, timestamp)
        
        print(f"\n[{timestamp.strftime('%m/%d/%y, %I:%M %p')}] Rohan: {user_message}\n")
        
        # Small delay for user input processing
        self.current_time += timedelta(minutes=2)
        
        return user_message

    def advance_time_simulation(self):
        """Advance time and show current status"""
        # Check for scheduled events first
        self.process_scheduled_events()
        
        # Show current time and any upcoming events
        upcoming_events = [e for e in self.time_manager.scheduled_events.values() 
                          if e.status == "scheduled" and e.event_time > self.current_time]
        
        if upcoming_events:
            next_event = min(upcoming_events, key=lambda x: x.event_time)
            time_until = next_event.event_time - self.current_time
            print(f"⏰ Current time: {self.current_time.strftime('%A, %B %d, %Y at %I:%M %p')}")
            print(f"   Next event: {next_event.description} in {time_until}")

    def run_conversation(self):
        """Main conversation loop with enhanced time management"""
        print("=== Multi-Agent Communication System Started ===")
        print(f"Client: Rohan")

        stm = STM(size=5)
        ltm = LTM()
        mood_mgr = MoodManager(stm, ltm, self.llm_instance, ROHAN_PROFILE)
        thread_mgr = ThreadManager(groq_client=self.llm_instance, storage_path="thread_storage.json")
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        rohan_agent = RohanAgent(ROHAN_PROFILE, stm, ltm, mood_mgr, self.llm_instance, thread_mgr)

        print(f"Available Agents: {', '.join(self.agents.keys())}")
        print("Type 'quit' or 'exit' to end the simulation\n")

        while True:
            # Process any scheduled events that should trigger
            self.advance_time_simulation()
            
            # Get next thread to process
            thread = self.get_next_thread_to_process()

            if not thread:
                user_message = self.process_user_response(rohan_agent, thread)
                
                if user_message.lower() in ["quit", "exit"]:
                    print("\nSimulation ended.")
                    break

                thread = self.create_new_thread(user_message)
                continue

            recipient = thread.assigned_agent
            print(f"\n--- Processing thread [{thread.thread_id}] - Next: {recipient} ---")

            if recipient == "Rohan":
                result = self.process_user_response(rohan_agent, thread)

                if result == "quit":
                    break
                elif result == "new_thread_created":
                    continue
                elif not result:
                    continue
                    
            else:
                rohan_message = None
                for speaker, message, timestamp in reversed(thread.messages):
                    if speaker == "Rohan":
                        rohan_message = message
                        break
                
                if not rohan_message:
                    print(f"Error: No message from Rohan found in thread {thread.thread_id}")
                    thread.close()
                    continue
                    
                agent_json_output = self.process_agent_response(thread, recipient)
                
                if not agent_json_output:
                    print(f"Error: Agent {recipient} failed to respond")
                    continue

            # Decide next routing
            dispatcher_decision = self.dispatcher_decide_routing(thread)
            
            thread.assigned_agent = dispatcher_decision["next_recipient"]
            
            print(f"Next: {thread.assigned_agent} | Reason: {dispatcher_decision.get('reason', 'No reason')}")
            
            # Check for thread completion
            if not thread.open_issues:
                print(f"Thread [{thread.thread_id}] resolved!")
                thread.close()

            active_threads = len([t for t in self.threads.values() if t.status == "open"])
            scheduled_events = len([e for e in self.time_manager.scheduled_events.values() if e.status == "scheduled"])
            print(f"Active threads: {active_threads} | Scheduled events: {scheduled_events}")

        print(f"\nFinal Summary:")
        print(f"Total threads created: {len(self.threads)}")
        resolved_threads = len([t for t in self.threads.values() if t.status == "closed"])
        print(f"Threads resolved: {resolved_threads}")
        total_events = len(self.time_manager.scheduled_events)
        completed_events = len([e for e in self.time_manager.scheduled_events.values() if e.status == "completed"])
        print(f"Events scheduled: {total_events} | Events completed: {completed_events}")
        print("Thank you for using the Multi-Agent Communication System!")