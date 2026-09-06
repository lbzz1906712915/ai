var PracticeTaxonomy = (function(){
  var categories = [
    {
      name:'公共',icon:'clipboard',sections:[
        {name:'基本知识',subject:'公共基础知识'},
        {name:'言语理解与表达',subject:'言语理解与表达'},
        {name:'数量关系',subject:'数量关系'},
        {name:'判断推理',subject:'判断推理'},
        {name:'资料分析',subject:'资料分析'}
      ]
    },
    {
      name:'数学',icon:'hash',sections:[
        {name:'高等数学',subject:'高等数学'},
        {name:'线性代数',subject:'线性代数'},
        {name:'概率论与数理统计',subject:'概率论与数理统计'}
      ]
    }
  ];

  var subjectIcons = {
    '公共':'clipboard',
    '基本知识':'book',
    '公共基础知识':'book',
    '言语理解与表达':'message',
    '数量关系':'hash',
    '判断推理':'search',
    '资料分析':'chart',
    '概率论与数理统计':'hash',
    '数学':'hash',
    '高等数学':'hash',
    '线性代数':'hash'
  };

  function icon(name){
    return '<svg class="ct-ic" aria-hidden="true"><use href="#'+(subjectIcons[name]||'book')+'"/></svg>';
  }

  function categoryIcon(category){
    return '<svg class="ct-ic" aria-hidden="true"><use href="#'+category.icon+'"/></svg>';
  }

  function sectionProgress(definition, byName){
    var source=byName[definition.subject];
    var topics=source?(source.topics||[]):[];
    if(definition.topics) topics=topics.filter(function(topic){ return definition.topics.indexOf(topic.topic_name)>=0; });
    var answered=definition.topics?topics.reduce(function(total,topic){ return total+topic.answered_count; },0):(source?source.answered_count:0);
    var correct=definition.topics?topics.reduce(function(total,topic){ return total+topic.correct_count; },0):(source?source.correct_count:0);
    var wrong=definition.topics?topics.reduce(function(total,topic){ return total+topic.wrong_count; },0):(source?source.wrong_count:0);
    return {
      subject_id:source?source.subject_id:'',
      subject_name:definition.name,
      answered_count:answered,
      correct_count:correct,
      wrong_count:wrong,
      accuracy:answered?correct/answered:0,
      topics:topics
    };
  }

  function progressGroups(subjects){
    var byName={};
    subjects.forEach(function(subject){ byName[subject.subject_name]=subject; });
    var claimed={};
    var groups=categories.map(function(category){
      var sections=category.sections.map(function(definition){
        claimed[definition.subject]=true;
        return sectionProgress(definition,byName);
      });
      return {name:category.name,icon:category.icon,sections:sections};
    });
    Object.keys(byName).filter(function(name){ return !claimed[name]; }).forEach(function(name){ groups[0].sections.push(sectionProgress({name:name,subject:name},byName)); });
    return groups;
  }

  function includes(name){
    return categories.some(function(category){ return category.sections.some(function(section){ return section.subject===name; }); });
  }

  /* 将「科目名 -> 数据」按大类分区；记录/题库用，避免科目标题与折叠头重复 */
  function subjectGroups(bySubject){
    var source=bySubject||{};
    var claimed={};
    var groups=categories.map(function(category){
      var items=[];
      category.sections.forEach(function(definition){
        var key=definition.subject;
        if(!source[key] || claimed[key]) return;
        claimed[key]=true;
        items.push({name:definition.name,subject:key,data:source[key]});
      });
      return {name:category.name,icon:category.icon,items:items};
    }).filter(function(group){ return group.items.length; });
    var rest=Object.keys(source).filter(function(name){ return !claimed[name]; }).sort();
    if(rest.length){
      groups.push({
        name:'其他',
        icon:'book',
        items:rest.map(function(name){ return {name:name,subject:name,data:source[name]}; })
      });
    }
    return groups;
  }

  return {
    categories:categories,
    icon:icon,
    categoryIcon:categoryIcon,
    includes:includes,
    progressGroups:progressGroups,
    subjectGroups:subjectGroups
  };
})();

