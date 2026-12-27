from pathlib import Path
import subprocess
import sys

import pytest

from shaft import Spec,drive_example,gear_example,design
from shaft_bundle import verify_zip
from shaft_cli import main
from shaft_report import html_bytes


@pytest.mark.parametrize("name,fn,d,fine",[("shaft",Spec,28,26.6),("drive",drive_example,32,31.1),
                                          ("gears",gear_example,30,28.2)])
def test_offline_examples(tmp_path,capsys,name,fn,d,fine):
    args=["--example",name]
    assert main(args)==0
    preview=capsys.readouterr().out
    assert "仅预览" in preview and "本轮推荐" not in preview
    path=tmp_path/"新建 核算.zip"
    assert main([*args,"--confirm","--fine","--ask","组合2怎么算的","--zip",str(path)])==0
    result=capsys.readouterr().out
    assert f"本轮推荐 Ø{d} mm" in result and f"细化建议 Ø{fine} mm" in result
    assert "按力和力矩平衡" in result and "整包复算一致" in result
    data=path.read_bytes()
    assert verify_zip(data)==(design(fn()),0,1)
    with pytest.raises(SystemExit) as exc:
        main([*args,"--confirm","--zip",str(path)])
    assert exc.value.code==2 and path.read_bytes()==data
    assert "目标文件已存在" in capsys.readouterr().err


def test_restore_html_and_zip_and_reset_view_after_edit(tmp_path,capsys):
    p=design(gear_example())
    old,new=tmp_path/"旧版.html",tmp_path/"新核算.zip"
    old.write_bytes(html_bytes(p,8,2))
    main(["--previous",str(old),"--confirm","--zip",str(new)])
    assert verify_zip(new.read_bytes())==(p,8,2)
    assert "查看组合 3" in capsys.readouterr().out
    main(["--previous",str(new),"--edit","只保留组合1","--edit","扭矩60Nm","--confirm"])
    out=capsys.readouterr().out
    assert "查看组合 1" in out and "基础扭矩 60 N·m" in out
    main(["--previous",str(new),"--confirm","--case","1","--view","28","--ask","哪项最接近上限"])
    assert "查看组合 1，Ø28 mm" in capsys.readouterr().out


@pytest.mark.parametrize("flags",[
    [],["--confirm","--case","0"],["--confirm","--view","29"],
    ["--confirm","--ask","无依据问题"],["--confirm","--edit","扭矩70Nm，未知尺寸5mm"],
    ["--confirm","--previous","missing.zip"],["--confirm","--previous","test.exe"],
    ["--confirm","--example","drive","--previous","x.zip"],
])
def test_invalid_requests_do_not_write(tmp_path,flags):
    path=tmp_path/"不可创建.zip"
    with pytest.raises(SystemExit) as exc:
        main([*flags,"--zip",str(path)])
    assert exc.value.code==2 and not path.exists()


def test_launch_without_site_or_web_packages(tmp_path):
    launcher=Path(__file__).parents[1]/"launcher.py"
    result=subprocess.run([sys.executable,"-E","-S","-X","utf8",str(launcher),"shaft","--confirm",
                           "--edit","轴承反力上限1N","--ask","为什么无解"],cwd=tmp_path,
                          encoding="utf8",capture_output=True,timeout=15,check=True)
    assert "本轮无解" in result.stdout and "单纯增大轴径无效" in result.stdout
