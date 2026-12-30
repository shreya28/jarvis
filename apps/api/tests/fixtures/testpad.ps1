# TEST ONLY: a small window for desktop-automation tests, so tests never touch the owner's own apps.
# A text box, a button that copies the text into a status label, a Send button and a check box. Closes itself after
# 5 minutes in case a test leaves it open.
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$form = New-Object System.Windows.Forms.Form
$form.Text = "JARVIS Test Pad"
$form.Size = New-Object System.Drawing.Size(420, 240)
$form.StartPosition = "CenterScreen"

$note = New-Object System.Windows.Forms.TextBox
$note.Name = "note"
$note.AccessibleName = "Note"
$note.Location = New-Object System.Drawing.Point(12, 12)
$note.Size = New-Object System.Drawing.Size(380, 24)
$form.Controls.Add($note)

$status = New-Object System.Windows.Forms.Label
$status.Name = "status"
$status.Text = "Status: ready"
$status.Location = New-Object System.Drawing.Point(12, 90)
$status.Size = New-Object System.Drawing.Size(380, 24)
$form.Controls.Add($status)

$copy = New-Object System.Windows.Forms.Button
$copy.Name = "copy"
$copy.Text = "Copy to status"
$copy.Location = New-Object System.Drawing.Point(12, 48)
$copy.Size = New-Object System.Drawing.Size(160, 30)
$copy.Add_Click({ $status.Text = "Status: " + $note.Text })
$form.Controls.Add($copy)

$send = New-Object System.Windows.Forms.Button
$send.Name = "send"
$send.Text = "Send"
$send.Location = New-Object System.Drawing.Point(200, 48)
$send.Size = New-Object System.Drawing.Size(100, 30)
$send.Add_Click({ $status.Text = "Status: sent" })
$form.Controls.Add($send)

$done = New-Object System.Windows.Forms.CheckBox
$done.Name = "done"
$done.Text = "Done"
$done.Location = New-Object System.Drawing.Point(12, 130)
$form.Controls.Add($done)

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 300000
$timer.Add_Tick({ $form.Close() })
$timer.Start()

[void]$form.ShowDialog()
