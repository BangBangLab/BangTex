@x
@p procedure pass_text;
label done;
@y
@p procedure pass_text;
label done,done1;
@z
@x
begin save_scanner_status:=scanner_status; scanner_status:=skipping; l:=0;
skip_line:=line;
loop@+  begin get_next;
@y
@!t:halfword;
@!cmd:eight_bits;
begin save_scanner_status:=scanner_status; scanner_status:=skipping; l:=0;
skip_line:=line;
loop@+  begin
  if state=token_list then if loc<>null then
    begin t:=info(loc);
    if t>=cs_token_flag then
      begin cmd:=eq_type(t-cs_token_flag);
      if (cmd<outer_call)and((cmd>car_ret)or(cmd<tab_mark)) then
        begin cur_cs:=t-cs_token_flag; cur_cmd:=cmd; cur_chr:=equiv(cur_cs);
        loc:=link(loc); goto done1;
        end;
      end
    else if (t<tab_token)or(t>=mac_param*max_char_val) then
      begin cur_cs:=0; cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
      if cur_cmd=left_brace then incr(align_state)
      else if cur_cmd=right_brace then decr(align_state);
      loc:=link(loc); goto done1;
      end;
    end;
  get_next;
  done1:
@z
