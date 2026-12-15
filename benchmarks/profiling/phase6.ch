Read-only landmarks for offline prefix analysis. Never change the input stream.

@x
begin if history<error_message_issued then history:=error_message_issued;
@y
begin bt_phase(11,0);
if history<error_message_issued then history:=error_message_issued;
@z

@x
begin first:=start; line:=line_stack[index];
@y
begin if name>19 then bt_phase(2,0);
first:=start; line:=line_stack[index];
@z

@x
if (n<0)or(n>15) then m:=16@+else m:=n;
s:=align_state; align_state:=1000000; {disable tab marks, etc.}
@y
if (n<0)or(n>15) then m:=16@+else m:=n;
bt_phase(9,m);
s:=align_state; align_state:=1000000; {disable tab marks, etc.}
@z

@x
begin line:=1;
if input_ln(cur_file,false) then do_nothing;
@y
begin line:=1; bt_phase(1,0);
if input_ln(cur_file,false) then do_nothing;
@z

@x
@<Initialize variables as |ship_out| begins@>;
@y
bt_phase(13,0);
@<Initialize variables as |ship_out| begins@>;
@z

@x
dvi_out(eop); incr(total_pages); cur_s:=-1;
@y
dvi_out(eop); incr(total_pages); cur_s:=-1;
bt_phase(5,0);
@z

@x
@<Clean up the memory by removing the break nodes@>;
pack_begin_line:=0;
@y
@<Clean up the memory by removing the break nodes@>;
pack_begin_line:=0; bt_phase(3,0);
@z

@x
begin @<Set the value of |output_penalty|@>;
@y
begin bt_phase(4,0);
@<Set the value of |output_penalty|@>;
@z

@x
begin @<Finish the extensions@>;
@y
begin bt_phase(14,0);
@<Finish the extensions@>;
@z

@x
  begin j:=write_stream(p);
  if subtype(p)=write_node then write_out(p)
@y
  begin j:=write_stream(p);
  if subtype(p)=write_node then bt_phase(6,j)
  else if subtype(p)=open_node then bt_phase(7,j)
  else bt_phase(8,j);
  if subtype(p)=write_node then write_out(p)
@z

@x
@!nl,@!sz:integer;
begin scan_general_text;
@y
@!nl,@!sz:integer;
begin bt_phase(10,0); scan_general_text;
@z
