
from django.urls import path

from .views import (
    StudentAttendanceReportView,
    TeacherAttendanceReportView,
)

app_name = 'reports'

urlpatterns = [
    path(
        'student/',
        StudentAttendanceReportView.as_view(),
        name='student_attendance_report',
    ),
    path(
        'teacher/',
        TeacherAttendanceReportView.as_view(),
        name='teacher_attendance_report',
    ),
]
