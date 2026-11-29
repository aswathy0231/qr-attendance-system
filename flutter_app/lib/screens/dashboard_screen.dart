import 'package:flutter/material.dart';

import '../models/student_model.dart';
import '../models/attendance_model.dart';
import '../services/api_service.dart';

import 'scanner_screen.dart';
import 'attendance_history_screen.dart';
import 'profile_screen.dart';
import 'login_screen.dart';

class DashboardScreen extends StatefulWidget {
  final StudentModel student;
  final String accessToken;

  const DashboardScreen({
    super.key,
    required this.student,
    required this.accessToken,
  });

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  final ApiService apiService = ApiService();

  List<AttendanceModel> attendanceRecords = [];
  bool isAttendanceLoading = true;
  String? attendanceError;

  int get totalClasses => attendanceRecords.length;

  int get attendedClasses => attendanceRecords
      .where((record) => record.status.toLowerCase() == 'present')
      .length;

  double get attendancePercentage {
    if (totalClasses == 0) return 0;
    return attendedClasses / totalClasses * 100;
  }

  @override
  void initState() {
    super.initState();
    _loadAttendanceSummary();
  }

  Future<void> _loadAttendanceSummary() async {
    try {
      final records = await apiService.getAttendanceHistory(
        studentId: widget.student.id,
        accessToken: widget.accessToken,
      );

      if (!mounted) return;

      setState(() {
        attendanceRecords = records;
        isAttendanceLoading = false;
        attendanceError = null;
      });
    } catch (e) {
      if (!mounted) return;

      setState(() {
        isAttendanceLoading = false;
        attendanceError = 'Could not load attendance summary.';
      });

      debugPrint('ATTENDANCE SUMMARY ERROR: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();

    const months = [
      'January',
      'February',
      'March',
      'April',
      'May',
      'June',
      'July',
      'August',
      'September',
      'October',
      'November',
      'December',
    ];

    const weekdays = [
      'Monday',
      'Tuesday',
      'Wednesday',
      'Thursday',
      'Friday',
      'Saturday',
      'Sunday',
    ];

    final formattedDate = '${now.day} ${months[now.month - 1]} ${now.year}';

    final formattedDay = weekdays[now.weekday - 1];

    String greeting;

    if (now.hour < 12) {
      greeting = 'Good morning!';
    } else if (now.hour < 17) {
      greeting = 'Good afternoon!';
    } else {
      greeting = 'Good evening!';
    }

    return Scaffold(
      backgroundColor: const Color(0xFFF7F8FC),
      body: SafeArea(
        child: SingleChildScrollView(
          child: Column(
            children: [
              // HEADER
              Container(
                height: 155,
                decoration: const BoxDecoration(
                  gradient: LinearGradient(
                    colors: [Color(0xFF1455D1), Color(0xFF2D70E5)],
                  ),
                  borderRadius: BorderRadius.only(
                    bottomLeft: Radius.circular(35),
                    bottomRight: Radius.circular(35),
                  ),
                ),
                padding: const EdgeInsets.all(20),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Icon(Icons.menu, color: Colors.white, size: 27),
                    const SizedBox(width: 20),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Hello, ${widget.student.name}',
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 17,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            greeting,
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 12,
                            ),
                          ),
                        ],
                      ),
                    ),
                    const Icon(Icons.notifications, color: Colors.white),
                  ],
                ),
              ),

              // DATE CARD
              Transform.translate(
                offset: const Offset(0, -35),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 18),
                  child: Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(15),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.06),
                          blurRadius: 10,
                        ),
                      ],
                    ),
                    child: Row(
                      children: [
                        const Icon(
                          Icons.calendar_month,
                          color: Color(0xFF175CD3),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text(
                                "Today's Date",
                                style: TextStyle(fontSize: 12),
                              ),
                              const SizedBox(height: 3),
                              Text(
                                formattedDate,
                                style: const TextStyle(
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ],
                          ),
                        ),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 14,
                            vertical: 7,
                          ),
                          decoration: BoxDecoration(
                            color: const Color(0xFFEAF1FF),
                            borderRadius: BorderRadius.circular(15),
                          ),
                          child: Text(
                            formattedDay,
                            style: const TextStyle(color: Color(0xFF175CD3)),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),

              // ATTENDANCE OVERVIEW
              Transform.translate(
                offset: const Offset(0, -20),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 18),
                  child: _buildAttendanceOverview(),
                ),
              ),

              // THREE MAIN CARDS
              Transform.translate(
                offset: const Offset(0, -10),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 15),
                  child: Row(
                    children: [
                      Expanded(
                        child: _dashboardCard(
                          context,
                          Icons.qr_code_scanner,
                          const Color(0xFF4057E8),
                          'Scan QR',
                          'Mark your attendance',
                          ScannerScreen(
                            studentId: widget.student.id,
                            accessToken: widget.accessToken,
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: _dashboardCard(
                          context,
                          Icons.assignment,
                          const Color(0xFF39B66A),
                          'Attendance',
                          'View attendance history',
                          AttendanceHistoryScreen(
                            studentId: widget.student.id,
                            accessToken: widget.accessToken,
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: _dashboardCard(
                          context,
                          Icons.person,
                          const Color(0xFFFF9D2E),
                          'Profile',
                          'View your profile',
                          ProfileScreen(student: widget.student),
                        ),
                      ),
                    ],
                  ),
                ),
              ),

              // LOGOUT BUTTON
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 18,
                  vertical: 15,
                ),
                child: SizedBox(
                  width: double.infinity,
                  height: 50,
                  child: ElevatedButton.icon(
                    onPressed: () {
                      Navigator.pushAndRemoveUntil(
                        context,
                        MaterialPageRoute(
                          builder: (context) => const LoginScreen(),
                        ),
                        (route) => false,
                      );
                    },
                    icon: const Icon(Icons.logout),
                    label: const Text(
                      'Logout',
                      style: TextStyle(
                        fontSize: 15,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFFE53935),
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  // ATTENDANCE OVERVIEW CARD
  Widget _buildAttendanceOverview() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(color: Colors.black.withValues(alpha: 0.04), blurRadius: 8),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Attendance Overview',
                  style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold),
                ),
              ),
              IconButton(
                onPressed: isAttendanceLoading ? null : _loadAttendanceSummary,
                icon: const Icon(Icons.refresh, color: Color(0xFF175CD3)),
                tooltip: 'Refresh attendance',
              ),
            ],
          ),
          if (isAttendanceLoading)
            const Padding(
              padding: EdgeInsets.all(16),
              child: Center(child: CircularProgressIndicator()),
            )
          else if (attendanceError != null)
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  attendanceError!,
                  style: const TextStyle(color: Colors.red),
                ),
                TextButton(
                  onPressed: _loadAttendanceSummary,
                  child: const Text('Try again'),
                ),
              ],
            )
          else if (totalClasses == 0)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 10),
              child: Text(
                'No completed classes available yet.',
                style: TextStyle(fontSize: 12, color: Color(0xFF667085)),
              ),
            )
          else ...[
            Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${attendancePercentage.toStringAsFixed(1)}%',
                        style: const TextStyle(
                          fontSize: 30,
                          fontWeight: FontWeight.bold,
                          color: Color(0xFF175CD3),
                        ),
                      ),
                      const SizedBox(height: 4),
                      const Text(
                        'Overall attendance',
                        style: TextStyle(
                          fontSize: 12,
                          color: Color(0xFF667085),
                        ),
                      ),
                    ],
                  ),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      '$attendedClasses / $totalClasses',
                      style: const TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const Text(
                      'Classes attended',
                      style: TextStyle(fontSize: 11, color: Color(0xFF667085)),
                    ),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 16),
            ClipRRect(
              borderRadius: BorderRadius.circular(10),
              child: LinearProgressIndicator(
                value: attendancePercentage / 100,
                minHeight: 8,
                backgroundColor: const Color(0xFFEAF1FF),
                valueColor: const AlwaysStoppedAnimation<Color>(
                  Color(0xFF175CD3),
                ),
              ),
            ),
            const SizedBox(height: 10),
            Text(
              '${totalClasses - attendedClasses} classes absent',
              style: const TextStyle(fontSize: 12, color: Color(0xFF667085)),
            ),
          ],
        ],
      ),
    );
  }

  // DASHBOARD NAVIGATION CARD
  Widget _dashboardCard(
    BuildContext context,
    IconData icon,
    Color color,
    String title,
    String description,
    Widget page,
  ) {
    return GestureDetector(
      onTap: () {
        Navigator.push(
          context,
          MaterialPageRoute(builder: (context) => page),
        ).then((_) => _loadAttendanceSummary());
      },
      child: Container(
        height: 170,
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(15),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withValues(alpha: 0.04),
              blurRadius: 8,
            ),
          ],
        ),
        child: Column(
          children: [
            Container(
              width: 55,
              height: 55,
              decoration: BoxDecoration(
                color: color,
                borderRadius: BorderRadius.circular(17),
              ),
              child: Icon(icon, color: Colors.white, size: 30),
            ),
            const SizedBox(height: 10),
            Text(
              title,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 13, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 5),
            Text(
              description,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 11),
            ),
          ],
        ),
      ),
    );
  }
}
