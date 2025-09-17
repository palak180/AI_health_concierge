"""
Thread Management System for Rohan Agent
========================================

This module implements a conversational thread management system that:
1. Tracks ongoing conversation topics until resolution
2. Maintains context across multiple interactions  
3. Provides thread awareness to the agent's system prompt
4. Automatically creates, updates, and closes threads based on conversation flow

Thread Storage: Currently in-memory (self.threads dict)
Future: Can be extended to persistent storage (JSON file, database)
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from enum import Enum
from dataclasses import dataclass, asdict
import uuid
from groq import Groq

class ThreadStatus(Enum):
    ACTIVE = "active"           # Currently being discussed
    WAITING = "waiting"         # Waiting for response/action from coach or Rohan
    RESOLVED = "resolved"       # Topic completed successfully
    STALE = "stale"            # No activity for too long, may need follow-up
    ARCHIVED = "archived"       # Permanently closed

class ThreadPriority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    URGENT = 4

class ThreadCategory(Enum):
    HEALTH_DATA = "health_data"     # Lab results, biometrics, measurements
    SCHEDULING = "scheduling"       # Appointments, availability, calendar
    GOALS = "goals"                # Progress tracking, targets, milestones
    URGENT_CARE = "urgent_care"    # Immediate health concerns, symptoms
    LIFESTYLE = "lifestyle"        # Diet, exercise, sleep, stress
    FOLLOW_UP = "follow_up"        # Medication, habits, check-ins
    GENERAL = "general"            # Misc conversations

@dataclass
class ThreadMessage:
    role: str  # "coach" or "rohan"
    content: str
    timestamp: datetime
    
    def to_dict(self):
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp.isoformat()
        }

@dataclass
class ConversationThread:
    thread_id: str
    topic: str
    category: ThreadCategory
    priority: ThreadPriority
    status: ThreadStatus
    created_at: datetime
    last_updated: datetime
    context: str = ""
    action_items: List[str] = None
    messages: List[ThreadMessage] = None
    resolution_summary: str = ""
    tags: List[str] = None
    
    def __post_init__(self):
        if self.action_items is None:
            self.action_items = []
        if self.messages is None:
            self.messages = []
        if self.tags is None:
            self.tags = []
    
    def add_message(self, role: str, content: str, timestamp: datetime = None):
        if timestamp is None:
            timestamp = datetime.now()
        
        message = ThreadMessage(role=role, content=content, timestamp=timestamp)
        self.messages.append(message)
        self.last_updated = timestamp
    
    def update_status(self, status: ThreadStatus, resolution_summary: str = ""):
        self.status = status
        self.last_updated = datetime.now()
        if resolution_summary:
            self.resolution_summary = resolution_summary
    
    def is_stale(self, days_threshold: int = 7) -> bool:
        """Check if thread hasn't been updated in too long"""
        return (datetime.now() - self.last_updated).days > days_threshold
    
    def get_summary(self) -> str:
        """Get a brief summary of the thread for display"""
        age_days = (datetime.now() - self.created_at).days
        msg_count = len(self.messages)
        
        summary = f"{self.topic} ({self.category.value}, {self.priority.name})"
        summary += f" - {age_days}d old, {msg_count} messages"
        
        if self.action_items:
            summary += f", {len(self.action_items)} pending actions"
        
        return summary
    
    def to_dict(self):
        return {
            "thread_id": self.thread_id,
            "topic": self.topic,
            "category": self.category.value,
            "priority": self.priority.value,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "last_updated": self.last_updated.isoformat(),
            "context": self.context,
            "action_items": self.action_items,
            "resolution_summary": self.resolution_summary,
            "tags": self.tags,
            "message_count": len(self.messages),
            "messages": [msg.to_dict() for msg in self.messages[-3:]]  # Last 3 messages only
        }

class ThreadManager:
    """
    Core thread management system that:
    - Analyzes conversations to detect new threads
    - Updates existing threads with new information
    - Closes threads when topics are resolved
    - Provides context for the agent's system prompt
    """
    
    def __init__(self, groq_client, storage_path: str = "thread_storage.json"):
        self.client = Groq(
            api_key=os.environ.get("GROQ_API_KEY"),  # or pass directly: api_key="your_actual_api_key"
        )

        self.threads: Dict[str, ConversationThread] = {}
        self.thread_counter = 1
        self.storage_path = storage_path
        
        # Load existing threads if available
        self.load_threads()
    
    def save_threads(self):
        """Save threads to persistent storage"""
        thread_data = {
            "threads": {tid: thread.to_dict() for tid, thread in self.threads.items()},
            "thread_counter": self.thread_counter,
            "last_saved": datetime.now().isoformat()
        }
        
        try:
            with open(self.storage_path, 'w') as f:
                json.dump(thread_data, f, indent=2)
        except Exception as e:
            print(f"Warning: Could not save threads: {e}")
    
    def load_threads(self):
        """Load threads from persistent storage"""
        if not os.path.exists(self.storage_path):
            return
        
        try:
            with open(self.storage_path, 'r') as f:
                data = json.load(f)
            
            self.thread_counter = data.get("thread_counter", 1)
            
            # Reconstruct threads from saved data
            for tid, thread_data in data.get("threads", {}).items():
                thread = self._dict_to_thread(thread_data)
                self.threads[tid] = thread
                
        except Exception as e:
            print(f"Warning: Could not load threads: {e}")
    
    def _dict_to_thread(self, data: dict) -> ConversationThread:
        """Convert dictionary back to ConversationThread object"""
        return ConversationThread(
            thread_id=data["thread_id"],
            topic=data["topic"],
            category=ThreadCategory(data["category"]),
            priority=ThreadPriority(data["priority"]),
            status=ThreadStatus(data["status"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            last_updated=datetime.fromisoformat(data["last_updated"]),
            context=data.get("context", ""),
            action_items=data.get("action_items", []),
            resolution_summary=data.get("resolution_summary", ""),
            tags=data.get("tags", [])
        )
    
    def analyze_conversation_for_threads(self, coach_msg: str, rohan_msg: str) -> Dict:
        """
        LLM-powered analysis to determine what thread actions are needed.
        This is the CORE intelligence of the thread system.
        """
        
        active_threads_context = self._get_active_threads_context()
        
        analysis_prompt = f"""
You are an expert conversation analyst for a health coaching AI. Your job is to manage conversational "threads" - ongoing topics that need tracking until they're naturally resolved.

CURRENT ACTIVE THREADS:
{active_threads_context}

RECENT CONVERSATION:
Coach: "{coach_msg}"
Rohan: "{rohan_msg}"

THREAD MANAGEMENT RULES:
1. CREATE new threads for:
   - Questions requiring follow-up (lab results pending, appointments to schedule)
   - Problems needing resolution (sleep issues, symptoms, concerns)
   - Goals requiring tracking (weight targets, fitness milestones)
   - Action items mentioned (schedule tests, start new habits)
   
2. UPDATE existing threads when:
   - New information is provided about an active topic
   - Progress updates are shared
   - Additional context is given
   
3. CLOSE threads when:
   - Clear resolution is achieved ("got the results, all normal")
   - Problem is solved ("sleep is much better now")
   - Goal is completed ("reached my target weight")
   - Topic reaches natural conclusion

CATEGORIES:
- health_data: Lab results, biometrics, test results, measurements
- scheduling: Appointments, availability, calendar coordination
- goals: Progress tracking, targets, milestone discussions  
- urgent_care: Immediate health concerns, symptoms, emergencies
- lifestyle: Diet, exercise, sleep patterns, stress management
- follow_up: Medication adherence, habit tracking, check-ins

PRIORITY LEVELS:
- urgent: Immediate health concerns, time-sensitive issues
- high: Important health matters, key goals
- medium: Regular tracking, routine follow-ups
- low: General discussion, minor topics

RESPONSE FORMAT (JSON only, no other text):
{{
    "actions": [
        {{
            "action": "create|update|close",
            "thread_id": "existing_id_only_if_updating_or_closing",
            "topic": "Brief descriptive title",
            "category": "health_data|scheduling|goals|urgent_care|lifestyle|follow_up",
            "priority": "low|medium|high|urgent",
            "context_summary": "Key information about this thread",
            "action_items": ["specific things that need to happen"],
            "resolution_reason": "why closing (only for close action)",
            "tags": ["relevant", "tags"]
        }}
    ],
    "reasoning": "Brief explanation of decisions"
}}

Be selective - don't create threads for casual chat. Focus on topics needing genuine follow-up.
"""

        try:
            chat_completion = self.client.chat.completions.create(
                model="llama3-70b-8192",
                messages=[{"role": "system", "content": analysis_prompt}],
                max_tokens=500,
                temperature=0.2  # Lower temperature for more consistent analysis
            )
            
            response = chat_completion.choices[0].message.content.strip()
            
            # Clean up response to extract JSON
            if '```json' in response:
                response = response.split('```json')[1].split('```')[0].strip()
            elif '```' in response:
                response = response.split('```')[1].split('```')[0].strip()
            
            return json.loads(response)
        
        except (json.JSONDecodeError, Exception) as e:
            print(f"Thread analysis error: {e}")
            # Return safe fallback
            return {"actions": [], "reasoning": "Analysis failed - no thread changes"}
    
    def process_conversation(self, coach_msg: str, rohan_msg: str) -> List[str]:
        """
        Main entry point: Process a new conversation turn and update threads accordingly.
        Returns list of human-readable updates for debugging/logging.
        """
        
        # Check for stale threads first
        self._mark_stale_threads()
        
        # Analyze conversation for thread actions
        analysis = self.analyze_conversation_for_threads(coach_msg, rohan_msg)
        
        updates = []
        
        # Process each action identified by the LLM
        for action_data in analysis.get("actions", []):
            action = action_data.get("action")
            
            try:
                if action == "create":
                    thread_id = self._create_thread(action_data, coach_msg, rohan_msg)
                    updates.append(f"📝 Created: {action_data.get('topic')} (#{thread_id})")
                    
                elif action == "update":
                    thread_id = action_data.get("thread_id")
                    if thread_id in self.threads:
                        self._update_thread(thread_id, action_data, coach_msg, rohan_msg)
                        updates.append(f"🔄 Updated: {self.threads[thread_id].topic}")
                    else:
                        updates.append(f"⚠️ Could not update thread {thread_id} - not found")
                        
                elif action == "close":
                    thread_id = action_data.get("thread_id")
                    if thread_id in self.threads:
                        self._close_thread(thread_id, action_data)
                        updates.append(f"✅ Closed: {self.threads[thread_id].topic}")
                    else:
                        updates.append(f"⚠️ Could not close thread {thread_id} - not found")
                        
            except Exception as e:
                updates.append(f"❌ Error processing {action}: {e}")
        
        # Save threads after processing
        self.save_threads()
        
        # Add reasoning if provided and in debug mode
        if analysis.get("reasoning") and len(updates) > 0:
            updates.append(f"💭 Reasoning: {analysis['reasoning']}")
        
        return updates
    
    def _create_thread(self, action_data: Dict, coach_msg: str, rohan_msg: str) -> str:
        """Create a new conversation thread"""
        thread_id = f"T{self.thread_counter:03d}"
        self.thread_counter += 1
        
        # Parse category and priority
        try:
            category = ThreadCategory(action_data.get("category", "general"))
        except ValueError:
            category = ThreadCategory.GENERAL
            
        try:
            priority_str = action_data.get("priority", "medium")
            priority_map = {
                "low": ThreadPriority.LOW,
                "medium": ThreadPriority.MEDIUM,
                "high": ThreadPriority.HIGH,
                "urgent": ThreadPriority.URGENT
            }
            priority = priority_map.get(priority_str, ThreadPriority.MEDIUM)
        except:
            priority = ThreadPriority.MEDIUM
        
        # Create thread
        thread = ConversationThread(
            thread_id=thread_id,
            topic=action_data.get("topic", "Untitled Thread"),
            category=category,
            priority=priority,
            status=ThreadStatus.ACTIVE,
            created_at=datetime.now(),
            last_updated=datetime.now(),
            context=action_data.get("context_summary", ""),
            action_items=action_data.get("action_items", []),
            tags=action_data.get("tags", [])
        )
        
        # Add initial messages
        thread.add_message("coach", coach_msg)
        thread.add_message("rohan", rohan_msg)
        
        self.threads[thread_id] = thread
        return thread_id
    
    def _update_thread(self, thread_id: str, action_data: Dict, coach_msg: str, rohan_msg: str):
        """Update an existing thread with new information"""
        thread = self.threads[thread_id]
        
        # Add new messages
        thread.add_message("coach", coach_msg)
        thread.add_message("rohan", rohan_msg)
        
        # Update context
        if action_data.get("context_summary"):
            if thread.context:
                thread.context += f" | {action_data['context_summary']}"
            else:
                thread.context = action_data["context_summary"]
        
        # Add new action items
        if action_data.get("action_items"):
            for item in action_data["action_items"]:
                if item not in thread.action_items:
                    thread.action_items.append(item)
        
        # Update tags
        if action_data.get("tags"):
            for tag in action_data["tags"]:
                if tag not in thread.tags:
                    thread.tags.append(tag)
        
        # Update priority if specified
        if action_data.get("priority"):
            try:
                priority_map = {
                    "low": ThreadPriority.LOW,
                    "medium": ThreadPriority.MEDIUM,
                    "high": ThreadPriority.HIGH,
                    "urgent": ThreadPriority.URGENT
                }
                thread.priority = priority_map.get(action_data["priority"], thread.priority)
            except:
                pass
    
    def _close_thread(self, thread_id: str, action_data: Dict):
        """Close/resolve a thread"""
        thread = self.threads[thread_id]
        
        resolution_summary = action_data.get("resolution_reason", "Thread completed")
        thread.update_status(ThreadStatus.RESOLVED, resolution_summary)
    
    def _mark_stale_threads(self, stale_days: int = 14):
        """Mark threads as stale if they haven't been updated recently"""
        cutoff_date = datetime.now() - timedelta(days=stale_days)
        
        for thread in self.threads.values():
            if (thread.status == ThreadStatus.ACTIVE and 
                thread.last_updated < cutoff_date):
                thread.status = ThreadStatus.STALE
    
    def _get_active_threads_context(self) -> str:
        """Generate context summary of active threads for LLM analysis"""
        active_threads = [
            t for t in self.threads.values() 
            if t.status in [ThreadStatus.ACTIVE, ThreadStatus.WAITING]
        ]
        
        if not active_threads:
            return "No active threads."
        
        context = []
        for thread in active_threads:
            age_days = (datetime.now() - thread.created_at).days
            context.append(
                f"- {thread.thread_id}: {thread.topic} "
                f"({thread.category.value}, {thread.priority.name} priority, {age_days}d old)"
            )
            if thread.context:
                context.append(f"  Context: {thread.context}")
            if thread.action_items:
                context.append(f"  Pending: {', '.join(thread.action_items[:2])}")
        
        return "\n".join(context)
    
    def get_system_prompt_context(self, max_threads: int = 5) -> str:
        """
        Generate thread context for inclusion in Rohan's system prompt.
        This is how threads influence the agent's behavior.
        """
        active_threads = [
            t for t in self.threads.values() 
            if t.status == ThreadStatus.ACTIVE
        ]
        
        if not active_threads:
            return "No ongoing conversation threads requiring attention."
        
        # Sort by priority and recency
        active_threads.sort(
            key=lambda x: (x.priority.value, -x.last_updated.timestamp()), 
            reverse=True
        )
        
        context_lines = ["ONGOING CONVERSATION THREADS (keep these in mind):"]
        
        for thread in active_threads[:max_threads]:
            days_old = (datetime.now() - thread.created_at).days
            
            context_lines.append(
                f"\n• {thread.topic} "
                f"({thread.category.value}, {thread.priority.name} priority, {days_old}d ago)"
            )
            
            if thread.context:
                # Limit context length for system prompt
                context_preview = thread.context[:120]
                if len(thread.context) > 120:
                    context_preview += "..."
                context_lines.append(f"  Context: {context_preview}")
            
            if thread.action_items:
                items_preview = ", ".join(thread.action_items[:2])
                if len(thread.action_items) > 2:
                    items_preview += f" (+{len(thread.action_items)-2} more)"
                context_lines.append(f"  Pending: {items_preview}")
        
        context_lines.append(
            "\nNote: Reference these threads naturally if the conversation touches on these topics. "
            "Show awareness of ongoing concerns and progress."
        )
        
        return "\n".join(context_lines)
    
    def get_thread_summary(self, include_resolved: bool = False) -> Dict:
        """Get comprehensive overview of all threads"""
        threads_by_status = {}
        for status in ThreadStatus:
            threads_by_status[status.value] = [
                t for t in self.threads.values() if t.status == status
            ]
        
        summary = {
            "total_threads": len(self.threads),
            "by_status": {
                status: len(threads) for status, threads in threads_by_status.items()
            },
            "active_threads": [t.get_summary() for t in threads_by_status[ThreadStatus.ACTIVE.value]],
            "waiting_threads": [t.get_summary() for t in threads_by_status[ThreadStatus.WAITING.value]],
        }
        
        if include_resolved:
            summary["resolved_threads"] = [
                t.get_summary() for t in threads_by_status[ThreadStatus.RESOLVED.value][-10:]  # Last 10
            ]
        
        return summary
    
    def get_thread_details(self, thread_id: str) -> Optional[Dict]:
        """Get detailed information about a specific thread"""
        if thread_id not in self.threads:
            return None
        
        return self.threads[thread_id].to_dict()
    
    def manually_close_thread(self, thread_id: str, reason: str = "Manually closed") -> bool:
        """Manually close a thread (for admin/debugging)"""
        if thread_id not in self.threads:
            return False
        
        self.threads[thread_id].update_status(ThreadStatus.RESOLVED, reason)
        self.save_threads()
        return True
    
    def manually_reopen_thread(self, thread_id: str) -> bool:
        """Manually reopen a resolved thread"""
        if thread_id not in self.threads:
            return False
        
        self.threads[thread_id].status = ThreadStatus.ACTIVE
        self.threads[thread_id].last_updated = datetime.now()
        self.save_threads()
        return True
    
    def cleanup_old_threads(self, days_old: int = 90):
        """Archive very old resolved threads to keep system clean"""
        cutoff_date = datetime.now() - timedelta(days=days_old)
        
        archived_count = 0
        for thread in self.threads.values():
            if (thread.status == ThreadStatus.RESOLVED and 
                thread.last_updated < cutoff_date):
                thread.status = ThreadStatus.ARCHIVED
                archived_count += 1
        
        if archived_count > 0:
            self.save_threads()
        
        return archived_count