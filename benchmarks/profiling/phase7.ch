Observe executed operations. A control sequence in an unexpanded definition
is not a read of the clock, and a deferred write is not an immediate write.

@x
assign_int: scanned_result(eqtb[m].int)(int_val);
@y
assign_int: begin
  if (m>=int_base+time_code)and(m<=int_base+year_code) then
    bt_phase(15,m-int_base-time_code);
  scanned_result(eqtb[m].int)(int_val);
end;
@z

@x
  elapsed_time_code: cur_val := get_microinterval;
  random_seed_code:  cur_val := random_seed;
@y
  elapsed_time_code: begin bt_phase(16,0); cur_val := get_microinterval; end;
  random_seed_code: begin bt_phase(17,0); cur_val := random_seed; end;
@z

@x
begin cat:=0; c:=cur_chr; @<Scan the argument for command |c|@>;
@y
begin cat:=0; c:=cur_chr;
if (c=uniform_deviate_code)or(c=normal_deviate_code) then bt_phase(17,1);
if c=pdf_creation_date_code then bt_phase(16,1);
if c=pdf_file_mod_date_code then bt_phase(18,0);
@<Scan the argument for command |c|@>;
@z

@x
  tex_input_type:=0; {Tell |open_input| we are \.{\\openin}.}
@y
  bt_phase(19,n);
  tex_input_type:=0; {Tell |open_input| we are \.{\\openin}.}
@z

@x
begin new_whatsit(special_node,write_node_size); write_stream(tail):=null;
@y
begin bt_phase(20,0);
new_whatsit(special_node,write_node_size); write_stream(tail):=null;
@z

@x
  random_seed := cur_val;
  init_randoms(random_seed);
@y
  bt_phase(17,2);
  random_seed := cur_val;
  init_randoms(random_seed);
@z
