Isolated experiment. Only consume an ordinary, already unexpandable token.
Leave loc unchanged for the full scanner on every other path.

@x
@p procedure get_x_token; {sets |cur_cmd|, |cur_chr|, |cur_tok|,
  and expands macros}
label restart,done;
begin restart: get_next;
@y
@p procedure get_x_token;
label restart,done,exit;
var t:halfword;
@!cmd:eight_bits;
begin restart:
if state=token_list then if loc<>null then
  begin t:=info(loc);
  if t>=cs_token_flag then
    begin cmd:=eq_type(t-cs_token_flag);
    if (cmd>car_ret) and (cmd<=max_command) then
      begin cur_cs:=t-cs_token_flag; cur_cmd:=cmd; cur_chr:=equiv(cur_cs);
      loc:=link(loc); cur_tok:=t; return;
      end;
    end
  else if (t>=spacer*max_char_val) and (t<(other_char+1)*max_char_val) then
    begin cur_cs:=0; cur_cmd:=t div max_char_val; cur_chr:=t mod max_char_val;
    loc:=link(loc); cur_tok:=t; return;
    end;
  end;
get_next;
@z

@x
done: if cur_cs=0 then cur_tok:=(cur_cmd*max_char_val)+cur_chr
else cur_tok:=cs_token_flag+cur_cs;
end;
@y
done: if cur_cs=0 then cur_tok:=(cur_cmd*max_char_val)+cur_chr
else cur_tok:=cs_token_flag+cur_cs;
exit:end;
@z
