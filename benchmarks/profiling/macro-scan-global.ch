@x
@p procedure get_token; {sets |cur_cmd|, |cur_chr|, |cur_tok|}
begin no_new_control_sequence:=false; get_next; no_new_control_sequence:=true;
@y
@p procedure get_token; {sets |cur_cmd|, |cur_chr|, |cur_tok|}
label exit;
var t:halfword;
@!cmd:eight_bits;
begin
if state=token_list then if loc<>null then
  begin t:=info(loc);
  if t>=cs_token_flag then
    begin cmd:=eq_type(t-cs_token_flag);
    if (cmd<outer_call)and((cmd>car_ret)or(cmd<tab_mark)) then
      begin cur_cs:=t-cs_token_flag; cur_cmd:=cmd; cur_chr:=equiv(cur_cs);
      cur_tok:=t; loc:=link(loc); no_new_control_sequence:=true; return;
      end;
    end
  else if (t<tab_token)or(t>=mac_param*max_char_val) then
    begin cur_cs:=0; cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    if cur_cmd=left_brace then incr(align_state)
    else if cur_cmd=right_brace then decr(align_state);
    cur_tok:=t; loc:=link(loc); no_new_control_sequence:=true; return;
    end;
  end;
no_new_control_sequence:=false; get_next; no_new_control_sequence:=true;
@z
@x
if cur_cs=0 then cur_tok:=(cur_cmd*max_char_val)+cur_chr
else cur_tok:=cs_token_flag+cur_cs;
end;
@y
if cur_cs=0 then cur_tok:=(cur_cmd*max_char_val)+cur_chr
else cur_tok:=cs_token_flag+cur_cs;
exit:end;
@z
