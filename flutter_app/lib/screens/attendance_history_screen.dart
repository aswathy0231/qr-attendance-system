import 'package:flutter/material.dart';

import '../models/attendance_model.dart';
import '../services/api_service.dart';

class AttendanceHistoryScreen extends StatefulWidget {
  final int studentId;
  final String accessToken;

  const AttendanceHistoryScreen({
    super.key,
    required this.studentId,
    required this.accessToken,
  });

  @override
  State<AttendanceHistoryScreen> createState() =>
      _AttendanceHistoryScreenState();
}

class _AttendanceHistoryScreenState extends State<AttendanceHistoryScreen> {
  // API service used to communicate with Django.
  final ApiService apiService = ApiService();

  // Attendance records received from the backend.
  List<AttendanceModel> attendanceRecords = [];

  // Currently selected filter.
  String selectedFilter = 'All';

  // Loading and error states.
  bool isLoading = true;
  String? errorMessage;

  @override
  void initState() {
    super.initState();
    _loadAttendanceHistory();
  }

  // ============================================================
  // LOAD ATTENDANCE HISTORY
  // ============================================================

  Future<void> _loadAttendanceHistory() async {
    if (!mounted) return;

    setState(() {
      isLoading = true;
      errorMessage = null;
    });

    try {
      final records = await apiService.getAttendanceHistory(
        studentId: widget.studentId,
        accessToken: widget.accessToken,
      );

      if (!mounted) return;

      setState(() {
        attendanceRecords = records;
        isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;

      setState(() {
        isLoading = false;
        errorMessage = 'Could not load attendance history.';
      });

      debugPrint('ATTENDANCE HISTORY ERROR: $e');
    }
  }

  // ============================================================
  // FILTER ATTENDANCE RECORDS
  // ============================================================

  List<AttendanceModel> get filteredRecords {
    if (selectedFilter == 'Present') {
      return attendanceRecords
          .where((record) => record.status.toLowerCase() == 'present')
          .toList();
    }

    if (selectedFilter == 'Absent') {
      return attendanceRecords
          .where((record) => record.status.toLowerCase() == 'absent')
          .toList();
    }

    return attendanceRecords;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF7F8FC),
      appBar: AppBar(
        backgroundColor: const Color(0xFF175CD3),
        foregroundColor: Colors.white,
        title: const Text(
          'Attendance History',
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
        ),
        centerTitle: true,
        actions: [
          IconButton(
            onPressed: isLoading ? null : _loadAttendanceHistory,
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh attendance history',
          ),
        ],
      ),
      body: Column(
        children: [
          // Attendance filters.
          Row(
            children: [
              Expanded(
                child: _Tab(
                  title: 'All',
                  selected: selectedFilter == 'All',
                  onTap: () {
                    setState(() {
                      selectedFilter = 'All';
                    });
                  },
                ),
              ),
              Expanded(
                child: _Tab(
                  title: 'Present',
                  selected: selectedFilter == 'Present',
                  onTap: () {
                    setState(() {
                      selectedFilter = 'Present';
                    });
                  },
                ),
              ),
              Expanded(
                child: _Tab(
                  title: 'Absent',
                  selected: selectedFilter == 'Absent',
                  onTap: () {
                    setState(() {
                      selectedFilter = 'Absent';
                    });
                  },
                ),
              ),
            ],
          ),

          // Attendance content.
          Expanded(child: _buildAttendanceContent()),
        ],
      ),
    );
  }

  // ============================================================
  // ATTENDANCE CONTENT
  // ============================================================

  Widget _buildAttendanceContent() {
    if (isLoading) {
      return const Center(child: CircularProgressIndicator());
    }

    if (errorMessage != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Icon(Icons.error_outline, size: 50, color: Colors.red),
              const SizedBox(height: 12),
              Text(
                errorMessage!,
                textAlign: TextAlign.center,
                style: const TextStyle(fontSize: 15),
              ),
              const SizedBox(height: 15),
              ElevatedButton(
                onPressed: _loadAttendanceHistory,
                child: const Text('Retry'),
              ),
            ],
          ),
        ),
      );
    }

    final records = filteredRecords;

    if (records.isEmpty) {
      return Center(
        child: Text(
          selectedFilter == 'All'
              ? 'No attendance records found.'
              : 'No ${selectedFilter.toLowerCase()} records found.',
          style: const TextStyle(fontSize: 14, color: Color(0xFF667085)),
        ),
      );
    }

    return RefreshIndicator(
      onRefresh: _loadAttendanceHistory,
      child: ListView.builder(
        padding: const EdgeInsets.all(14),
        itemCount: records.length,
        itemBuilder: (context, index) {
          final record = records[index];

          return AttendanceItem(
            subject: record.subject,
            professor: record.professor,
            date: record.date,
            time: record.time,
            present: record.status.toLowerCase() == 'present',
          );
        },
      ),
    );
  }
}

// ============================================================
// FILTER TAB
// ============================================================

class _Tab extends StatelessWidget {
  final String title;
  final bool selected;
  final VoidCallback onTap;

  const _Tab({
    required this.title,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 15),
        decoration: BoxDecoration(
          border: Border(
            bottom: BorderSide(
              color: selected ? const Color(0xFF175CD3) : Colors.transparent,
              width: 2,
            ),
          ),
        ),
        child: Text(
          title,
          textAlign: TextAlign.center,
          style: TextStyle(
            color: selected ? const Color(0xFF175CD3) : Colors.black,
            fontWeight: selected ? FontWeight.bold : FontWeight.normal,
          ),
        ),
      ),
    );
  }
}

// ============================================================
// ATTENDANCE RECORD CARD
// ============================================================

class AttendanceItem extends StatelessWidget {
  final String subject;
  final String professor;
  final String date;
  final String time;
  final bool present;

  const AttendanceItem({
    super.key,
    required this.subject,
    required this.professor,
    required this.date,
    required this.time,
    required this.present,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(13),
      ),
      child: Row(
        children: [
          // Present or absent icon.
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: present
                  ? const Color(0xFF3DBA70)
                  : const Color(0xFFE84444),
            ),
            child: Icon(
              present ? Icons.check : Icons.close,
              color: Colors.white,
              size: 20,
            ),
          ),
          const SizedBox(width: 12),

          // Subject and professor.
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  subject,
                  style: const TextStyle(
                    fontWeight: FontWeight.bold,
                    fontSize: 13,
                  ),
                ),
                const SizedBox(height: 5),
                Text(
                  professor,
                  style: const TextStyle(
                    fontSize: 11,
                    color: Color(0xFF667085),
                  ),
                ),
              ],
            ),
          ),

          // Date, time and status.
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(date, style: const TextStyle(fontSize: 10)),
              Text(time, style: const TextStyle(fontSize: 10)),
              const SizedBox(height: 5),
              Text(
                present ? 'Present' : 'Absent',
                style: TextStyle(
                  fontSize: 10,
                  color: present ? Colors.green : Colors.red,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
