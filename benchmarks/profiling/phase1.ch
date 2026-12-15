Diagnostic change file, applied after the configured XeTeX changes.
An access is a fence even if it overwrites or invalidates the result.

@x
begin node_size(p):=s; link(p):=empty_flag;
@y
begin p:=bt_touch(p,4); node_size(p):=s; link(p):=empty_flag;
@z

@x
@d width(#) == mem[#+width_offset].sc {width of the box, in sp}
@d depth(#) == mem[#+depth_offset].sc {depth of the box, in sp}
@d height(#) == mem[#+height_offset].sc {height of the box, in sp}
@y
@d width(#) == mem[bt_touch(#,1)+width_offset].sc
@d depth(#) == mem[bt_touch(#,1)+depth_offset].sc
@d height(#) == mem[bt_touch(#,1)+height_offset].sc
@z

@x
@d native_glyph_count(#)==mem[#+4].qqqq.b3
@d native_glyph_info_ptr(#)==mem[#+5].ptr
@y
@d native_glyph_count(#)==mem[bt_touch(#,2)+4].qqqq.b3
@d native_glyph_info_ptr(#)==mem[bt_touch(#,2)+5].ptr
@z

@x
    if native_glyph_info_ptr(#) <> null_ptr then begin
@y
    if native_glyph_info_ptr(bt_touch(#,4)) <> null_ptr then begin
@z

@x
native_word_node, native_word_node_AT: begin words:=native_size(p);
@y
native_word_node, native_word_node_AT: begin words:=native_size(bt_touch(p,3));
@z

@x
  setPoint(corners[0], xField(bounds), yField(bounds));
@y
  bt_picture_used;
  setPoint(corners[0], xField(bounds), yField(bounds));
@z
