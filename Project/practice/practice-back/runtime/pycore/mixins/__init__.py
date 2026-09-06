"""Domain handler mixins for the practice backend.

Each module exposes one or more mixin classes whose methods are used to compose
the final PracticeHandler (see pycore.handler). No routing logic lives here;
each method corresponds to exactly one HTTP endpoint handler.
"""
from .dashboard import DashboardMixin, HealthMixin, ProgressMixin, RecordsMixin, WeakPointsMixin
from .materials import MaterialsMixin
from .practice import PracticeMixin
from .question_sets import QuestionSetsMixin
from .questions import QuestionsMixin
from .subjects import SubjectsMixin

__all__ = [
    "DashboardMixin", "HealthMixin", "ProgressMixin", "RecordsMixin",
    "WeakPointsMixin", "MaterialsMixin", "PracticeMixin", "QuestionSetsMixin",
    "QuestionsMixin", "SubjectsMixin",
]
