Observe executed operations. Instrument the entry to each audited branch
so the offline trace and the optional preamble audit remain independent.

@x
assign_int: begin
@y
assign_int: begin
  if (m>=int_base+time_code)and(m<=int_base+year_code) then
    bt_phase(15,m-int_base-time_code);
@z

@x
  elapsed_time_code: begin
@y
  elapsed_time_code: begin
    bt_phase(16,0);
@z

@x
  random_seed_code: begin
@y
  random_seed_code: begin
    bt_phase(17,0);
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
