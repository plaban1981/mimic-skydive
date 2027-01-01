# A harmless window to practise on: one text box and one Save button.
Add-Type -AssemblyName System.Windows.Forms
$form = New-Object Windows.Forms.Form
$form.Text = "Tern Practice"; $form.Width = 520; $form.Height = 260; $form.TopMost = $true
$box = New-Object Windows.Forms.TextBox
$box.Multiline = $true; $box.SetBounds(20, 20, 460, 110); $box.AccessibleName = "Note"
$button = New-Object Windows.Forms.Button
$button.Text = "Save note"; $button.SetBounds(20, 150, 140, 40)
$status = New-Object Windows.Forms.Label
$status.Text = "Not saved"; $status.SetBounds(180, 160, 280, 30)
$button.Add_Click({ $status.Text = "Saved $($box.Text.Length) characters" })
$form.Controls.AddRange(@($box, $button, $status))
$form.Add_Shown({ $form.Activate(); $box.Focus() })
[void]$form.ShowDialog()
