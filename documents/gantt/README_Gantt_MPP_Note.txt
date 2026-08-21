AfriSolve Hub - Gantt Chart / Microsoft Project Note
=====================================================

File: AfriSolve_Gantt_Chart.xml

This machine does not have Microsoft Project installed, and there is no
Python library available here that can write the true binary .mpp format
directly. Producing a byte-correct .mpp without Microsoft Project itself
(or a Java-based library such as MPXJ, which is also not installed) is not
possible in this environment.

What was produced instead is AfriSolve_Gantt_Chart.xml, written in
Microsoft Project's own XML interchange schema
(xmlns="http://schemas.microsoft.com/project"). This is a format Microsoft
Project reads NATIVELY:

  1. Open Microsoft Project.
  2. File > Open > browse to AfriSolve_Gantt_Chart.xml.
  3. Project will import it directly as a fully-formed schedule: all tasks,
     durations, start/finish dates, predecessor dependencies, and the two
     named resources (Ezekiel Baah, Emmanuel Awuet Awuku) with their task
     assignments, grouped under phase summary tasks.
  4. File > Save As > choose "Project (*.mpp)" as the file type, and save
     as AfriSolve_Gantt_Chart.mpp.

That last step is a single click/save inside Microsoft Project and produces
a fully genuine .mpp file - the XML above carries 100% of the schedule
data, so nothing is lost or approximated in that conversion.

A second file, AfriSolve_Gantt_Chart.xlsx, is also included in this folder
as a fallback: a plain-Excel rendering of the same schedule with a visual
Gantt bar per task and a dedicated "Critical Path" sheet, viewable by
anyone without Microsoft Project installed at all.
